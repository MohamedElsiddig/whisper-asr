"""TTS: emoji and pictographs are removed before speaking (all languages). Never raises, never logs; text without
emoji comes back byte-identical. (c)/(r)/TM signs are kept."""
from __future__ import annotations

import re

_E = ("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\U0001F1E6-\U0001F1FF"
      "\uFE0E\uFE0F\U0001F3FB-\U0001F3FF]")
# ZWJ (U+200D) and the keycap mark (U+20E3) are removed only when attached to an emoji: ZWJ is a real joiner in
# Persian/Urdu/Indic text.
_EMOJI = re.compile(f"{_E}+(?:\u200D{_E}+)*")
_KEYCAP = re.compile("([0-9#*])\uFE0F?\u20E3")
_SPACES = re.compile(r"[ \t]{2,}")


def strip_emoji(text: str) -> str:
    try:
        if not (_EMOJI.search(text) or _KEYCAP.search(text)):
            return text
        return _SPACES.sub(" ", _EMOJI.sub("", _KEYCAP.sub(r"\1", text))).strip()
    except Exception:  # noqa: BLE001 - speech must never fail on this
        return text


__all__ = ["strip_emoji"]
