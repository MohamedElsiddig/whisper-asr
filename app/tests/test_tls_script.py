"""Item 6: scripts/tls.sh keeps the private key on FORCE=1, rotates it on ROTATE_KEY=1 and writes the public part.

Runs the real script with the test hooks (`TLS_DIR` = a scratch directory, never the real run/tls, and
`TLS_OPENSSL_LOCAL=1` = the image's own openssl instead of a Docker-in-Docker run). The expected fingerprint is
computed here, independently, with the server's own DER reader (tls_info.py).
"""
import base64
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from whisper_app import tls_info

SCRIPT = next((p for p in (Path(__file__).resolve().parents[1] / "scripts" / "tls.sh",
                           Path(__file__).resolve().parents[2] / "scripts" / "tls.sh") if p.exists()), None)
pytestmark = pytest.mark.skipif(SCRIPT is None or shutil.which("openssl") is None or shutil.which("sh") is None,
                                reason="needs scripts/tls.sh, openssl and sh")


def run_tls(tmp_path, **env):
    out = tmp_path / "tls"
    full = {**os.environ, "TLS_DIR": str(out), "TLS_OPENSSL_LOCAL": "1", "TLS_DAYS": "30", **env}
    for k in ("FORCE", "ROTATE_KEY", "TLS_HOSTS"):
        if k not in env:
            full.pop(k, None)
    r = subprocess.run(["sh", str(SCRIPT)], env=full, capture_output=True, text=True, timeout=120, cwd=str(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    return out, r.stdout


def snapshot(out: Path) -> dict:
    crt = (out / "server.crt").read_text()
    der = tls_info._cert_der(str(out / "server.crt"))
    return {"key": (out / "server.key").read_bytes(), "crt": crt, "spki": tls_info.spki_sha256_b64(der),
            "file": (out / "public" / "spki_sha256").read_text().strip()}


def sans(out: Path) -> str:
    return subprocess.run(["openssl", "x509", "-in", str(out / "server.crt"), "-noout", "-ext", "subjectAltName"],
                          capture_output=True, text=True, check=True).stdout


def test_first_run_writes_the_certificate_the_key_and_the_public_part(tmp_path):
    out, stdout = run_tls(tmp_path, TLS_HOSTS="192.168.1.50 gpu-laptop.local")
    s = snapshot(out)
    assert s["file"] == s["spki"] and len(base64.b64decode(s["file"])) == 32           # base64 of sha256 over the SPKI DER
    assert (out / "server.key").stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in (out / "public").iterdir()) == ["server.crt", "spki_sha256"]
    assert (out / "public" / "server.crt").read_text() == s["crt"]
    assert "192.168.1.50" in sans(out) and "gpu-laptop.local" in sans(out)
    assert re.search(r"key fingerprint \(SPKI sha256\) ([0-9A-F]{4} ){7}[0-9A-F]{4}", stdout)
    assert tls_info.short(s["spki"]) in stdout                                         # the printed short form is the server's


def test_the_public_directory_never_holds_the_key(tmp_path):
    out, _ = run_tls(tmp_path)
    (out / "public" / "server.key").write_text("-----BEGIN PRIVATE KEY-----\nleft by an earlier run\n")   # a stray copy
    run_tls(tmp_path)
    run_tls(tmp_path, FORCE="1")
    run_tls(tmp_path, ROTATE_KEY="1")
    for f in (out / "public").iterdir():
        assert "PRIVATE KEY" not in f.read_text(), f.name
    assert sorted(p.name for p in (out / "public").iterdir()) == ["server.crt", "spki_sha256"]
    assert "PRIVATE KEY" in (out / "server.key").read_text()


def test_a_plain_rerun_changes_nothing(tmp_path):
    out, _ = run_tls(tmp_path)
    before = snapshot(out)
    _, stdout = run_tls(tmp_path)
    assert snapshot(out) == before and "already exists" in stdout


def test_force_keeps_the_key_and_the_pin_but_reissues_the_certificate(tmp_path):
    out, _ = run_tls(tmp_path)
    before = snapshot(out)
    _, stdout = run_tls(tmp_path, FORCE="1", TLS_HOSTS="10.9.8.7")
    after = snapshot(out)
    assert after["key"] == before["key"] and after["spki"] == before["spki"] and after["file"] == before["file"]
    assert after["crt"] != before["crt"] and "10.9.8.7" in sans(out)                   # new SANs, same key
    assert "keeping the existing private key" in stdout


def test_rotate_key_makes_a_new_key_and_a_new_pin(tmp_path):
    out, _ = run_tls(tmp_path)
    before = snapshot(out)
    _, stdout = run_tls(tmp_path, ROTATE_KEY="1")
    after = snapshot(out)
    assert after["key"] != before["key"] and after["spki"] != before["spki"] and after["file"] == after["spki"]
    assert "creating a new RSA 2048 private key" in stdout
    run_tls(tmp_path, FORCE="1", ROTATE_KEY="1")                                      # both together, as `make tls FORCE=1 ROTATE_KEY=1`
    assert snapshot(out)["spki"] != after["spki"]


def test_force_with_a_missing_key_creates_one(tmp_path):
    out, _ = run_tls(tmp_path)
    (out / "server.key").unlink()
    run_tls(tmp_path, FORCE="1")
    assert (out / "server.key").stat().st_size > 0 and snapshot(out)["file"] == snapshot(out)["spki"]


def test_a_missing_public_part_is_rewritten_without_touching_the_certificate(tmp_path):
    out, _ = run_tls(tmp_path)
    before = snapshot(out)
    shutil.rmtree(out / "public")
    run_tls(tmp_path)
    assert snapshot(out) == before



@pytest.mark.parametrize("env", [{"FORCE": "1"}, {"ROTATE_KEY": "1"}])
def test_an_openssl_failure_leaves_the_old_certificate_and_key(tmp_path, env):
    out, _ = run_tls(tmp_path)
    before = snapshot(out)
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "openssl").write_text("#!/bin/sh\necho boom >&2\nexit 1\n")
    (fake / "openssl").chmod(0o755)
    full = {**os.environ, "TLS_DIR": str(out), "TLS_OPENSSL_LOCAL": "1", "PATH": f"{fake}:{os.environ['PATH']}", **env}
    r = subprocess.run(["sh", str(SCRIPT)], env=full, capture_output=True, text=True, timeout=60, cwd=str(tmp_path))
    assert r.returncode != 0
    assert snapshot(out) == before
    assert (out / "server.key").stat().st_mode & 0o777 == 0o600
    assert not list(out.glob("*.new"))


def test_script_parses_under_every_available_shell():
    """Regression: macOS /bin/sh is bash 3.2, which rejects a `case ... ;;` inside `$(...)` (make tls was broken there)."""
    shells = [s for s in ("sh", "bash", "dash", "busybox") if shutil.which(s)]
    for name in shells:
        cmd = ["busybox", "ash", "-n"] if name == "busybox" else [name, "-n"]
        r = subprocess.run([*cmd, str(SCRIPT)], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, f"{name} -n: {r.stderr}"
    if shutil.which("bash"):
        r = subprocess.run(["bash", "--posix", "-n", str(SCRIPT)], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, f"bash --posix -n: {r.stderr}"
