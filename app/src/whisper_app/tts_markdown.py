"""Markdown -> plain speech text, for every TTS voice and language (LLM replies carry Markdown that a voice would
read aloud as "asterisk"). Plain text comes back byte for byte; it never raises and never logs the text.

Choices: fenced code keeps its content (only the fence lines go); bare http(s) URLs are dropped (spelling one out
is unlistenable), link text and image alt text are kept."""
import re

_TRIGGER = re.compile(r"[*_~`#\[<>|]|^\s*(?:[-+]|\d+[.)])\s|https?://|^\s*-{3,}\s*$", re.M)
_FENCE = re.compile(r"^[ \t]*(?:```|~~~)[^\n]*(?:\n|$)", re.M)
_TAGS = "br|hr|p|div|span|b|i|u|s|em|strong|del|ins|code|pre|a|ul|ol|li|h[1-6]|table|thead|tbody|tr|td|th|blockquote|sub|sup|img|font"
_TAG = re.compile(rf"</?(?:{_TAGS})(?:\s+[\w:-]+\s*=[^<>\n]*|\s*)/?>", re.I)
_IMAGE = re.compile(r"!\[([^\]\n]*)\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+\"[^\"\n]*\")?\)")
_LINK = re.compile(r"\[([^\]\n]+)\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+\"[^\"\n]*\")?\)")
_URL = re.compile(r"https?://[^\s<>]*[^\s<>.,;:!?)\]\"'”’]")
_RULE = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$", re.M)
_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$", re.M)
_BULLET = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?=\S)(.*)$", re.M)
_QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)+", re.M)
_TABLE_SEP = re.compile(r"^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*(?:\n|\Z)", re.M)
_TABLE_ROW = re.compile(r"^[ \t]*\|(.*)$|^([^|\n]*(?:\|[^|\n]*){2,})$", re.M)
_CODE = re.compile(r"`+([^`\n]+?)`+")
_BOLD_ITALIC = re.compile(r"(?<![\w*])\*{3}(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*{3}(?![\w*])")
_BOLD = re.compile(r"(?<![\w*])\*\*(?=[^\s*])([^\n]{1,300}?)(?<=[^\s*])\*\*(?![\w*])")
_BOLD_U = re.compile(r"(?<![\w_])__(?=[^\s_])([^\n]{1,300}?)(?<=[^\s_])__(?![\w_])")
_STRIKE = re.compile(r"(?<![\w~])~~(?=[^\s~])([^\n]{1,300}?)(?<=[^\s~])~~(?![\w~])")
_ITALIC = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])")
_ITALIC_U = re.compile(r"(?<![\w_])_(?=[^\s_])([^_\n]+?)(?<=[^\s_])_(?![\w_])")
_SPACES = re.compile(r"[ \t]{2,}")
_END = ".!?…؟:;,،؛"


def _stop(s: str) -> str:
    s = s.rstrip()
    return s if not s or s[-1] in _END else s + "."


def _row(m: re.Match) -> str:
    cells = [c.strip() for c in (m.group(1) if m.group(1) is not None else m.group(2)).strip().strip("|").split("|")]
    return _stop(", ".join(c for c in cells if c))


def _convert(text: str) -> str:
    t = _FENCE.sub("", text)
    t = _TAG.sub(" ", t)
    t = _IMAGE.sub(r"\1", t)
    t = _LINK.sub(r"\1", t)
    t = _URL.sub("", t)
    t = _RULE.sub("", t)
    t = _HEADING.sub(lambda m: _stop(m.group(1)), t)
    t = _BULLET.sub(lambda m: _stop(m.group(1)), t)
    t = _QUOTE.sub("", t)
    t = _TABLE_SEP.sub("", t)
    t = _TABLE_ROW.sub(_row, t)
    t = _CODE.sub(r"\1", t)
    for rx in (_BOLD_ITALIC, _BOLD, _BOLD_U, _STRIKE, _ITALIC, _ITALIC_U):
        t = rx.sub(r"\1", t)
    t = _SPACES.sub(" ", t)
    return re.sub(r"[ \t]+$|^[ \t]+(?=\S)", "", t, flags=re.M) if t != text else text


def strip_markdown(text: str) -> str:
    """`text` as plain speech text; unchanged when it holds no Markdown. Never raises."""
    try:
        if not isinstance(text, str) or not _TRIGGER.search(text):
            return text
        return _convert(text)
    except Exception:  # noqa: BLE001 - speech must never fail on formatting; the text is not logged
        return text
