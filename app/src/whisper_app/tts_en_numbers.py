"""English TTS: plain decimals are read with "point" ("23.5" -> "23 point 5", "3.14" -> "3 point 1 4").

Left alone: times, versions/IPs/dates (2+ dots), a sentence-ending full stop, currency (symbol or code), tokens glued to
letters (v2.0, 3.5mm). Never raises, never logs; text without a plain decimal comes back byte-identical."""
from __future__ import annotations

import re

_CUR = "$€£¥₹"
_VERSIONED = ("iOS", "OS", "Android", "Python", "Windows", "Linux", "version", "Version", "ver", "Ver", "v")
_NOT_VERSION = "".join(f"(?<!{w}\\s)" for w in _VERSIONED)     # "iOS 17.2" is a version, not a decimal
_DECIMAL = re.compile(
    rf"(?<![\w.,:/{_CUR}+-])(?<![A-Z]{{3}}\s){_NOT_VERSION}"  # not glued to a word, a number, a time, currency, version
    r"(-?)([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\.([0-9]+)"
    rf"(?![\w]|\.[0-9]|:[0-9]|,[0-9]|\s?[{_CUR}]|\s[A-Z]{{3}}\b)"
)


def _say(m: re.Match) -> str:
    return f"{m.group(1)}{m.group(2)} point {' '.join(m.group(3))}"


def english_decimals(text: str) -> str:
    try:
        return _DECIMAL.sub(_say, text)
    except Exception:  # noqa: BLE001 - speech must never fail on number handling
        return text


__all__ = ["english_decimals"]
