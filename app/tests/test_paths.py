import os

import pytest

from whisper_app.paths import PathRejected, resolve_allowed


@pytest.fixture
def roots(host):
    (host / "Downloads" / "rec.m4a").write_bytes(b"x")
    (host / "Downloads" / "sub").mkdir()
    (host / "Library" / "secret.m4a").write_bytes(b"x")
    return str(host), [str(host / d) for d in ("Downloads", "Desktop", "Documents")]


def test_tilde_and_absolute_allowed(roots, host):
    home, allowed = roots
    assert resolve_allowed("~/Downloads/rec.m4a", home, allowed) == os.path.realpath(host / "Downloads" / "rec.m4a")
    assert resolve_allowed(str(host / "Downloads" / "rec.m4a"), home, allowed).endswith("rec.m4a")


@pytest.mark.parametrize("path, reason", [
    ("~/Library/secret.m4a", "outside"),
    ("~/Downloads/../Library/secret.m4a", "outside"),
    ("/etc/passwd", "outside"),
    ("~root/x.m4a", "only ~"),
    ("Downloads/rec.m4a", "absolute"),
    ("~/Downloads/missing.m4a", "not found"),
    ("~/Downloads/sub", "regular file"),
    ("~/Downloads/a\x00b", "NUL"),
    ("", "required"),
])
def test_rejected(roots, path, reason):
    home, allowed = roots
    with pytest.raises(PathRejected, match=reason):
        resolve_allowed(path, home, allowed)


def test_symlink_escape_rejected(roots, host):
    home, allowed = roots
    os.symlink(host / "Library" / "secret.m4a", host / "Downloads" / "link.m4a")
    os.symlink(host / "Library", host / "Documents" / "lib")
    with pytest.raises(PathRejected, match="outside"):
        resolve_allowed("~/Downloads/link.m4a", home, allowed)
    with pytest.raises(PathRejected, match="outside"):
        resolve_allowed("~/Documents/lib/secret.m4a", home, allowed)


def test_prefix_sibling_not_allowed(roots, host):
    """~/Downloads-evil must not match the ~/Downloads root by string prefix."""
    home, allowed = roots
    (host / "Downloads-evil").mkdir()
    (host / "Downloads-evil" / "a.m4a").write_bytes(b"x")
    with pytest.raises(PathRejected, match="outside"):
        resolve_allowed("~/Downloads-evil/a.m4a", home, allowed)
