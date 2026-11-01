"""Supertonic 3 (Arabic text-to-speech, CPU) through the Paradee companion (Supertonic stage S3, decisions #65/#60b).

The same companion container as Paradee (`tts/paradee/server.py`): it takes `model: "supertonic"` on /load, /unload and
/synthesize. This client is the Paradee one with that field added, Supertonic's own voice and a shorter part size
(150 characters: the first audio of a long answer comes from a short first part). The app downloads and verifies the
18 pinned files into the `tts-models` volume (voice_models.py) and asks the companion to `/load` them; nothing is
ever downloaded by this class.

Voices: `ar_female` -> the companion's `F1` (the same name LFM3 used for Arabic, so stored listener rows and Home
Assistant pipelines keep working). There is no male voice (owner, 31 Oct). No GPU: no gpu_share.

A companion without a `supertonic` block in /health is an old image: state `not_supported` (the console says
"update the voice companion (make tts-up)") and NOTHING Supertonic is ever sent to it: not /load, not /synthesize
(it would ignore `model` and answer 422 unknown_voice) and not /unload (it would ignore `model` and unload Paradee).

Never logs the text, and never puts it in an error.
"""
from .tts import TtsVoice
from .tts_paradee import ParadeeEngine
from .utterance import EngineError

MODEL_ID = "supertonic-3"
VERSION = "3"
HF_URL = "https://huggingface.co/Supertone/supertonic-3"
ATTRIBUTION = {"name": "Supertone", "url": HF_URL}
DESCRIPTION = "Supertonic 3 (Supertone) — Arabic TTS"
VOICES = (TtsVoice("ar_female", "Arabic — female", ("ar",), VERSION, default=True),)
VOICE_NAMES = tuple(v.name for v in VOICES)
VOICE_MAP = {"ar_female": "F1"}                    # listener voice -> the companion's voice style
COMPANION_MODEL = "supertonic"
UPDATE_COMPANION = "update the voice companion (make tts-up)"


class SupertonicEngine(ParadeeEngine):
    engine = "supertonic"
    model_id = MODEL_ID
    max_part_chars = 150
    companion_model = COMPANION_MODEL
    log_name = "tts supertonic"

    # --- descriptive ---
    def voices(self) -> list[TtsVoice]:
        return list(VOICES)

    def program(self, listener_name: str) -> dict:
        return {"attribution": dict(ATTRIBUTION), "description": DESCRIPTION, "version": VERSION}

    # --- hooks ---
    def _voice_names(self) -> tuple[str, ...]:
        return VOICE_NAMES

    def _synth_body(self, part: str, voice: str) -> dict:
        # no `speed`: the companion's own Supertonic default (1.05) applies
        return {"text": part, "voice": VOICE_MAP[voice], **self._model_field()}

    # --- companion state ---
    @staticmethod
    def block(health: dict | None) -> dict | None:
        b = health.get("supertonic") if isinstance(health, dict) else None
        return b if isinstance(b, dict) else None

    async def state(self) -> tuple[bool, str | None]:
        h = await self.health()
        if h is None:
            return False, "offline"
        b = self.block(h)
        if b is None:
            return False, "not_supported"       # an old companion image: UPDATE_COMPANION
        if b.get("loaded"):
            return True, None
        if self.load_spec() is None:
            return False, "model_missing"
        if b.get("loading"):
            return False, "loading"
        return True, None                       # on disk, not loaded yet: the first request loads it

    async def _old_companion(self) -> bool:
        """True when the companion answers /health (cached a moment) without a `supertonic` block."""
        h = await self.health()
        return h is not None and self.block(h) is None

    async def synthesize(self, part: str, voice: str):
        # no files on disk -> the parent's model_missing (as load() does); only then is an old image the problem
        if voice in VOICE_NAMES and part.strip() and self.load_spec() is not None and await self._old_companion():
            raise EngineError("engine_unavailable")     # -> 409 not_supported, UPDATE_COMPANION
        async for chunk in super().synthesize(part, voice):
            yield chunk

    async def unload(self) -> None:
        if await self._old_companion():                 # an old /unload ignores `model` and would unload Paradee
            return
        await super().unload()

    async def load(self) -> dict:
        if self.load_spec() is None:
            raise EngineError("model_missing")
        h = await self.health(fresh=True)
        if h is None:
            raise EngineError("offline")
        if self.block(h) is None:               # an old companion would answer 422 bad_files; never send it
            raise EngineError("engine_unavailable")
        return await super().load()


__all__ = ["SupertonicEngine", "VOICES", "VOICE_NAMES", "VOICE_MAP", "MODEL_ID", "ATTRIBUTION", "HF_URL",
           "UPDATE_COMPANION"]
