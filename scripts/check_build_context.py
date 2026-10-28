#!/usr/bin/env python3
"""Prove the build contexts carry no secrets and no machine state (#50).

The two images are built from two contexts:

    .            -> app/Dockerfile        (docker-compose.yml: build.context = .)
    worker/cuda  -> worker/cuda/Dockerfile.api

A build context is uploaded to the daemon (or to a *remote* builder), so a `.env` or a transcript that is not
ignored leaves the machine even when no Dockerfile COPYs it. This script writes sentinel files at those paths in
a **scratch copy** of each context (never in the repository) and fails when one of them would be sent.

Two modes:

  docker (default)  Authoritative, and offline: the scratch context — the real `.dockerignore`, the sentinels
                    and a few files that MUST ship — is built with `FROM scratch` + `COPY . /ctx`; the image's
                    filesystem is exported and listed, so Docker's own matcher answers, not this script.
  static            Matches the same paths against the `.dockerignore` rules here (Go filepath.Match + `**`,
                    last match wins, a match on a parent directory ignores everything under it). Used when no
                    daemon answers, or with --static.

    python3 scripts/check_build_context.py            # both contexts, docker mode when possible
    python3 scripts/check_build_context.py --static   # no daemon needed
    python3 scripts/check_build_context.py --verbose  # also list the files that must ship
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# --- what must never reach an image ----------------------------------------------------------------------------
# Relative to the context root. `.env` at the root and `worker/cuda/.env` are the two real files on this machine
# (the app's settings + provider keys, and the token the app issued to the CUDA worker).
SECRETS = {
    "repo root": [
        ".env",
        ".env.bak",
        "app/.env",
        "worker/cuda/.env",
        "worker/cuda/.env.bak",
        "worker/agent/.env",
    ],
    "worker/cuda": [
        ".env",
        ".env.bak",
        "static/.env",
    ],
}
STATE = {
    "repo root": [
        "worker/cuda/data/jobs.jsonl",
        "worker/cuda/models/model.bin",
        "worker/cuda/models/text/clean-up.gguf",
        "worker/cuda/audio/rec.wav",
        "worker/cuda/shots/dashboard.png",
        "run/worker-setup.json",
        "run/tls/key.pem",
        "Downloads/meeting.m4a",
        "qa/notes.json",
        "design/whisper-ui/spec.html",
        "web/node_modules/left-pad/index.js",
        "app/src/whisper_app/__pycache__/main.cpython-313.pyc",
    ],
    "worker/cuda": [
        "data/jobs.jsonl",
        "models/model.bin",
        "models/text/clean-up.gguf",
        "audio/rec.wav",
        "shots/dashboard.png",
        "static/__pycache__/x.pyc",
    ],
}
# The other half of the check: the ignore rules must not have become so broad that the image loses its inputs.
MUST_SHIP = {
    "repo root": [
        "app/Dockerfile",
        "app/requirements.txt",
        "app/src/whisper_app/main.py",
        "worker/agent/install.sh",
        "web/package.json",
        "web/src/index.css",
        "docker-compose.yml",
    ],
    "worker/cuda": [
        "Dockerfile.api",
        "server.py",
        "models.py",
        "textruntime.py",
        "static/index.html",
    ],
}
CONTEXTS = {
    "repo root": ROOT,
    "worker/cuda": ROOT / "worker" / "cuda",
}

FORBIDDEN = {name: SECRETS[name] + STATE[name] for name in CONTEXTS}


# --- static matcher (Docker's semantics, for the no-daemon case) -----------------------------------------------
def _compile(pattern: str) -> str:
    """One .dockerignore pattern -> a regex over a slash-separated relative path (Go filepath.Match + `**`)."""
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")   # zero or more leading directories
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return "".join(out)


def read_rules(context: Path) -> list[tuple[bool, re.Pattern[str]]]:
    path = context / ".dockerignore"
    if not path.is_file():
        raise SystemExit(f"no .dockerignore in {context}")
    rules: list[tuple[bool, re.Pattern[str]]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        if negate:
            line = line[1:].strip()
        line = os.path.normpath(line).replace(os.sep, "/")
        rules.append((negate, re.compile(r"\A" + _compile(line) + r"\Z")))
    return rules


def static_ignored(rules, rel: str) -> bool:
    """Last matching rule wins; a rule matching a parent directory ignores everything under it."""
    parts = rel.split("/")
    prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    ignored = False
    for negate, rx in rules:
        if any(rx.match(p) for p in prefixes):
            ignored = not negate
    return ignored


# --- scratch context ----------------------------------------------------------------------------------------
def make_scratch(name: str, context: Path, where: Path) -> Path:
    """A copy of the context's rules plus the sentinels and the files that must survive them."""
    scratch = where / name.replace("/", "-")
    scratch.mkdir(parents=True)
    shutil.copyfile(context / ".dockerignore", scratch / ".dockerignore")
    for rel in FORBIDDEN[name]:
        target = scratch / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("sentinel\n", encoding="utf-8")
    for rel in MUST_SHIP[name]:
        target = scratch / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("needed\n", encoding="utf-8")
    (scratch / "Dockerfile.probe").write_text("FROM scratch\nCOPY . /ctx\n", encoding="utf-8")
    return scratch


# --- docker mode (authoritative, offline) -------------------------------------------------------------------
def docker_available() -> bool:
    try:
        return subprocess.run(
            ["docker", "info"], capture_output=True, timeout=20
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def docker_context_files(scratch: Path, tag: str) -> list[str]:
    """Build `FROM scratch` + `COPY . /ctx`, export the image and list what actually arrived."""
    run = lambda *a, **k: subprocess.run(
        a, capture_output=True, text=True, timeout=180, cwd=scratch, **k
    )
    build = run("docker", "build", "-q", "-f", "Dockerfile.probe", "-t", tag, ".")
    if build.returncode != 0:
        tail = (build.stderr or build.stdout).strip().splitlines()
        raise RuntimeError(tail[-1] if tail else "docker build failed")
    created = run("docker", "create", tag, "/bin/true")
    if created.returncode != 0:
        raise RuntimeError(created.stderr.strip())
    cid = created.stdout.strip()
    try:
        exported = subprocess.run(
            ["docker", "export", cid], capture_output=True, timeout=180
        )
        if exported.returncode != 0:
            raise RuntimeError(exported.stderr.decode("utf-8", "replace").strip())
        listing = subprocess.run(
            ["tar", "-t"], input=exported.stdout, capture_output=True, timeout=180
        )
        if listing.returncode != 0:
            raise RuntimeError(listing.stderr.decode("utf-8", "replace").strip())
    finally:
        run("docker", "rm", "-f", cid)
    files = []
    for raw in listing.stdout.decode("utf-8", "replace").splitlines():
        if raw.startswith("ctx/") and not raw.endswith("/"):
            files.append(raw[len("ctx/"):])
    return files


def check_docker(name: str, context: Path, where: Path, verbose: bool) -> list[str]:
    scratch = make_scratch(name, context, where)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower())
    tag = f"whisper-ctx-check:{slug}"
    try:
        present = set(docker_context_files(scratch, tag))
    finally:
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True, timeout=60)
    problems = [f"LEAK  {name}: {rel} would be sent to the builder" for rel in FORBIDDEN[name] if rel in present]
    problems += [f"LOST  {name}: {rel} is missing from the context" for rel in MUST_SHIP[name] if rel not in present]
    if verbose:
        print(f"     docker listed {len(present)} file(s) for {name}")
    return problems


# --- static mode -------------------------------------------------------------------------------------------
def check_static(name: str, context: Path, verbose: bool) -> list[str]:
    rules = read_rules(context)
    problems = [
        f"LEAK  {name}: {rel} would be sent to the builder"
        for rel in FORBIDDEN[name] if not static_ignored(rules, rel)
    ]
    problems += [
        f"LOST  {name}: {rel} is excluded by .dockerignore"
        for rel in MUST_SHIP[name] if static_ignored(rules, rel)
    ]
    if verbose:
        print(f"     rules: {len(rules)} pattern(s) in {context / '.dockerignore'}")
    return problems


# --- main --------------------------------------------------------------------------------------------------
def self_test() -> int:
    """Prove the matcher fails on the bug this script exists for: a bare `.env` covers only the root one."""
    failures: list[str] = []
    where = Path(tempfile.mkdtemp(prefix="build-context-selftest."))
    try:
        # The root .dockerignore as it was before #50 S3 (the worker token file leaked into the app context).
        old = where / "old"
        old.mkdir()
        (old / ".dockerignore").write_text(".env\nrun\nworker/cuda/models\n", encoding="utf-8")
        old_rules = read_rules(old)
        if not static_ignored(old_rules, ".env"):
            failures.append("the old rules stopped ignoring the root .env")
        if static_ignored(old_rules, "worker/cuda/.env"):
            failures.append("the old rules unexpectedly ignored worker/cuda/.env — the self-test proves nothing")

        # The current root rules: both token files ignored, the image's own inputs kept.
        now_rules = read_rules(CONTEXTS["repo root"])
        for rel in (".env", "worker/cuda/.env", "worker/cuda/.env.bak", "worker/cuda/models/x.gguf",
                    "run/worker-setup.json", "Downloads/a.m4a"):
            if not static_ignored(now_rules, rel):
                failures.append(f"{rel} is not ignored by the current .dockerignore")
        for rel in MUST_SHIP["repo root"]:
            if static_ignored(now_rules, rel):
                failures.append(f"{rel} is excluded by the current .dockerignore")
    finally:
        shutil.rmtree(where, ignore_errors=True)
    for line in failures:
        print(f"FAIL {line}")
    print(f"self-test: {'failed' if failures else 'ok'}")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Check the Docker build contexts for secrets and machine state.")
    ap.add_argument("--static", action="store_true", help="reason from .dockerignore only (no daemon)")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="check the checker (no daemon needed)")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    use_docker = not args.static
    if use_docker and not docker_available():
        print("note: no Docker daemon answering — falling back to --static (rules, not a real build)")
        use_docker = False
    print(f"build context check: {'docker (authoritative)' if use_docker else 'static (.dockerignore)'}")

    problems: list[str] = []
    where = Path(tempfile.mkdtemp(prefix="build-context."))
    try:
        for name, context in CONTEXTS.items():
            print(f"  {name} ({context})")
            try:
                found = (
                    check_docker(name, context, where, args.verbose)
                    if use_docker
                    else check_static(name, context, args.verbose)
                )
            except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                # A broken build must not look like a pass: say it and fall back to the rule matcher.
                print(f"     docker check unavailable ({exc}) — using the rules")
                found = check_static(name, context, args.verbose)
            for line in found:
                print(f"     {line}")
            if not found:
                print(f"     ok: {len(FORBIDDEN[name])} never sent, {len(MUST_SHIP[name])} still sent")
            problems += found
    finally:
        shutil.rmtree(where, ignore_errors=True)

    if problems:
        print(f"\nFAILED: {len(problems)} problem(s) — fix .dockerignore before building or publishing an image.")
        return 1
    print("\nOK: no .env, token file, model weights, recording, transcript or generated output in any context.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
