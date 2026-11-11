#!/usr/bin/env python3
"""Paired apps for the native worker (#50 S2): per-app tokens for a REMOTE app that uses this Mac's worker.

Stdlib only (no mlx), so the setup agent can run it with any Python 3.9+ and `worker.py` loads it by path, the
way it loads `cuda/idletimers.py`. The file is `$WORKER_DATA_DIR/paired-apps.json` (default
`~/Library/Application Support/Whisper ASR/worker`), mode 0600 in a 0700 folder:

    {"version": 1, "lan": {"bind": "0.0.0.0", "port": 9002},
     "apps": [{"id": "p_1a2b3c4d", "label": "gpu-laptop (http://192.168.1.50:8010)", "sha256": "<hex>",
               "allow_from": ["192.168.1.50"], "created_at": "2026-11-10T12:00:00Z"}]}

* Only a SHA-256 of each token is stored (the token is 43 random URL-safe characters). It is compared in constant
  time. The worker's own `WORKER_TOKEN` is never read, written or compared here: the two credentials never touch.
* The token is read from **stdin**, never from argv (`ps` would show it).
* Writes are atomic (temp file + `os.replace`, umask 077). A corrupt file reads as "no paired apps" and is reported
  through `PairedStore.error`; it never raises into the worker.

CLI (the agent and the Makefile use it):
    python3 -I worker/paired_tokens.py add --label L [--allow-from IP ...] [--port N] [--bind ADDR] < token
    python3 -I worker/paired_tokens.py list | revoke <id|label> | path        (--data-dir DIR to override)
"""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
import threading
from datetime import datetime, timezone

# The agent greps worker.py for this exact marker to learn whether a running worker can pair (keep it in both).
PAIRED_TOKENS_VERSION = 1
FILE_NAME = "paired-apps.json"
DEFAULT_BIND = "0.0.0.0"
DEFAULT_PORT = 9002
LOOPBACK = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def default_data_dir(env=None):
    source = os.environ if env is None else env
    return os.path.expanduser(source.get("WORKER_DATA_DIR") or "~/Library/Application Support/Whisper ASR/worker")


def file_path(data_dir=None):
    return os.path.join(os.path.expanduser(data_dir) if data_dir else default_data_dir(), FILE_NAME)


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _empty():
    return {"version": PAIRED_TOKENS_VERSION, "lan": {"bind": DEFAULT_BIND, "port": DEFAULT_PORT}, "apps": []}


def _clean(raw):
    """A parsed file -> the shape the rest of the code relies on (unknown shapes raise ValueError)."""
    if not isinstance(raw, dict):
        raise ValueError("not a JSON object")
    lan = raw.get("lan") if isinstance(raw.get("lan"), dict) else {}
    port = lan.get("port", DEFAULT_PORT)
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("lan.port is not a port number")
    bind = lan.get("bind", DEFAULT_BIND)
    if not isinstance(bind, str) or not bind:
        raise ValueError("lan.bind is not an address")
    apps = []
    for app in raw.get("apps") or []:
        if not isinstance(app, dict) or not isinstance(app.get("sha256"), str) or len(app["sha256"]) != 64:
            raise ValueError("an app entry has no sha256")
        allow = app.get("allow_from") or []
        if not isinstance(allow, list) or not all(isinstance(a, str) for a in allow):
            raise ValueError("allow_from is not a list of addresses")
        apps.append({"id": str(app.get("id") or ""), "label": str(app.get("label") or ""),
                     "sha256": app["sha256"].lower(), "allow_from": list(allow),
                     "created_at": str(app.get("created_at") or "")})
    return {"version": PAIRED_TOKENS_VERSION, "lan": {"bind": bind, "port": port}, "apps": apps}


def load(path):
    """-> (data, error). Missing file: empty, no error. Unreadable / corrupt: empty plus the reason."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return _clean(json.load(fh)), None
    except FileNotFoundError:
        return _empty(), None
    except (OSError, ValueError) as exc:        # json.JSONDecodeError is a ValueError
        return _empty(), f"{type(exc).__name__}: {exc}"


def save(path, data):
    """Atomic write, 0600, in a 0700 folder."""
    folder = os.path.dirname(path) or "."
    old = os.umask(0o077)
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".paired-", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
                fh.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    finally:
        os.umask(old)


def add(path, label, token, allow_from=(), port=None, bind=None):
    """Pair an app. The same label replaces its own entry, so a re-run never piles up stale tokens."""
    if len(token) < 16:
        raise ValueError("the token must be at least 16 characters")
    if not label.strip():
        raise ValueError("a label is required")
    data, error = load(path)
    if error:
        data = _empty()            # a corrupt file is replaced by the new one (the old content was unusable anyway)
    data["apps"] = [a for a in data["apps"] if a["label"] != label]
    # One listener serves every paired app: moving it would silently break the others' pairings.
    if data["apps"] and ((port is not None and port != data["lan"]["port"])
                         or (bind and bind != data["lan"]["bind"])):
        raise ValueError(f"{len(data['apps'])} other app(s) are paired on {data['lan']['bind']}:{data['lan']['port']}; "
                         "revoke them before changing the LAN port or address")
    entry = {"id": "p_" + secrets.token_hex(4), "label": label, "sha256": hash_token(token),
             "allow_from": [a for a in allow_from if a],
             "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    data["apps"].append(entry)
    if port is not None:
        data["lan"]["port"] = port
    if bind:
        data["lan"]["bind"] = bind
    save(path, _clean(data))
    return entry


def revoke(path, key):
    """Remove the entry whose id or label is `key`. -> the removed entries (an empty list when none matched)."""
    data, error = load(path)
    if error:
        raise ValueError(f"{path} is unreadable ({error})")
    gone = [a for a in data["apps"] if key in (a["id"], a["label"])]
    if gone:
        data["apps"] = [a for a in data["apps"] if a not in gone]
        save(path, data)
    return gone


def match(data, token, client_ip=None):
    """The entry this token belongs to, or None. Every entry is compared (constant time per entry), and an entry
    with a non-empty `allow_from` only accepts the listed addresses (loopback always passes: the agent's own check)."""
    digest = hash_token(token or "").encode()
    found = None
    for app in data["apps"]:
        if hmac.compare_digest(digest, app["sha256"].encode()) and found is None:
            found = app
    if found is None:
        return None
    allow = found["allow_from"]
    if allow and client_ip not in LOOPBACK and client_ip not in allow:
        return None
    return found


class PairedStore:
    """The file, re-read only when its mtime changes (pairing and revoking never restart the worker)."""

    def __init__(self, path):
        self.path = path
        self.error = None
        self._stamp = "unset"
        self._data = _empty()
        self._lock = threading.Lock()

    def refresh(self):
        try:
            st = os.stat(self.path)
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            stamp = None
        with self._lock:
            if stamp != self._stamp:
                self._stamp = stamp
                self._data, self.error = load(self.path) if stamp is not None else (_empty(), None)
            return self._data

    def match(self, token, client_ip=None):
        return match(self.refresh(), token, client_ip)


def _cli(argv):
    ap = argparse.ArgumentParser(prog="paired_tokens.py", description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", help="the worker's WORKER_DATA_DIR (default: the worker's own default)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add", help="pair an app; the token is read from stdin")
    p_add.add_argument("--label", required=True)
    p_add.add_argument("--allow-from", action="append", default=[], help="client address (repeatable)")
    p_add.add_argument("--port", type=int)
    p_add.add_argument("--bind")
    sub.add_parser("list")
    p_rev = sub.add_parser("revoke")
    p_rev.add_argument("key", help="an id (p_...) or a label")
    sub.add_parser("path")
    args = ap.parse_args(argv)
    path = file_path(args.data_dir)
    if args.cmd == "path":
        print(path)
        return 0
    if args.cmd == "list":
        data, error = load(path)
        if error:
            print(f"ERROR {path} is unreadable: {error}", file=sys.stderr)
            return 1
        lan = data["lan"]
        print(f"{len(data['apps'])} paired app(s); LAN listener {lan['bind']}:{lan['port']} "
              f"({'open' if data['apps'] else 'closed: nobody is paired'})")
        for app in data["apps"]:
            print(f"  {app['id']}  {app['label']}  from {','.join(app['allow_from']) or 'any address'}  "
                  f"paired {app['created_at']}")
        return 0
    if args.cmd == "revoke":
        try:
            gone = revoke(path, args.key)
        except (ValueError, OSError) as exc:
            print(f"ERROR {exc}", file=sys.stderr)
            return 1
        if not gone:
            print(f"ERROR no paired app has the id or label {args.key!r} (try: list)", file=sys.stderr)
            return 1
        print("revoked " + ", ".join(f"{a['id']} ({a['label']})" for a in gone))
        return 0
    token = sys.stdin.readline().strip()
    try:
        entry = add(path, args.label, token, args.allow_from, args.port, args.bind)
    except (ValueError, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    print(f"paired {entry['id']} ({entry['label']})")       # never the token or its hash
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
