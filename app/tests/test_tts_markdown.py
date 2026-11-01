"""strip_markdown: Markdown to plain speech text for every voice; plain text is untouched."""
import pytest

from whisper_app.tts_markdown import strip_markdown as sm

CASES = [
    ("This is **bold** and __bold__ and *it* and _it_ and ~~gone~~.", "This is bold and bold and it and it and gone."),
    ("***both*** ok", "both ok"),
    ("Use `pip install` now", "Use pip install now"),
    ("# Title\nbody", "Title.\nbody"),
    ("## Sub ##\nx", "Sub.\nx"),
    ("- one\n* two\n+ three\n1. four\n2) five", "one.\ntwo.\nthree.\nfour.\nfive."),
    ("See [the docs](https://a.b/c_(d)) now", "See the docs now"),
    ("![a cat](x.png) here", "a cat here"),
    ("Go to https://example.com/x?y=1. Then stop", "Go to . Then stop"),
    ("> quoted\n> more", "quoted\nmore"),
    ("| a | b |\n|---|---|\n| 1 | 2 |", "a, b.\n1, 2."),
    ("line<br>two <b>bold</b>", "line two bold"),
    ("```py\nx = 1\n```\nend", "x = 1\nend"),
    ("a  b   c **d**", "a b c d"),
    ("**نص** عريض و _مائل_", "نص عريض و مائل"),
]


@pytest.mark.parametrize("src,out", CASES)
def test_converts(src, out):
    assert sm(src) == out
    assert sm(out) == out
    assert sm(sm(src)) == sm(src)


@pytest.mark.parametrize("plain", [
    "Hello, world.", "snake_case_word and my_var_name here", "2*3 = 6 and 4 * 5", "a lone * star", "x_ y _z",
    "Tom & Jerry", "if a<b and c>d", "Price: 5 - 3 = 2", "الساعة 19:45", "الساعة السابعة وخمس وأربعون دقيقة مساءً",
    "Call 1. then 2", "tag #hashtag", "", "line\n\nline",
])
def test_plain_text_unchanged(plain):
    assert sm(plain) == plain


def test_never_raises():
    assert sm(None) is None  # type: ignore[arg-type]
    assert sm(5) == 5  # type: ignore[arg-type]
