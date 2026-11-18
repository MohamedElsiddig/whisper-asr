"""P9.2 B1+B2: connectors (Slack, Linear, GitHub) and the one note send (docs/API-CONTRACT.md "P9.2 — Connectors").

Nothing here runs on its own: the only entry points are the routes in `connectors_api.py` (an owner click behind the
access password). The assistant, MCP, /v1, the summary/chat code and every scheduler never import this module (a test
greps for it). Egress is fixed: the hosts below, https, no redirects, no proxy env, so a saved value can never aim a
request elsewhere. Secrets are never returned or logged (hints only); sent text is never stored or logged.
"""
import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from .ids import now_iso, ulid
from .lm_proxy import _IN_PROXY
from .notes import NoteError
from .providers import key_hint

log = logging.getLogger(__name__)

KINDS = ("slack_webhook", "linear", "github")
DEFAULT_LABEL = {"slack_webhook": "Slack", "linear": "Linear", "github": "GitHub"}
ALLOWED_HOSTS = ("hooks.slack.com", "api.linear.app", "api.github.com")
SECRET_RE = {                                   # also keeps whitespace / control characters out of headers
    "slack_webhook": re.compile(r"^https://hooks\.slack\.com/services/[A-Za-z0-9/_-]{8,200}$"),
    "linear": re.compile(r"^[A-Za-z0-9_-]{10,200}$"),
    "github": re.compile(r"^[A-Za-z0-9_]{10,255}$"),
}
SECRET_WORDS = {"slack_webhook": "Slack incoming webhook URL", "linear": "Linear API key", "github": "GitHub token"}
REPO_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
TEAM_RE = re.compile(r"[A-Za-z0-9-]{1,64}")
CLIENT_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
MAX_CONNECTORS, MAX_REPOS = 20, 10
MAX_MESSAGE, MAX_ISSUES, MAX_TITLE, MAX_ISSUE_BODY, TIMEOUT_SEC = 4000, 20, 256, 10_000, 10.0
STALE_SENDING_SEC = 900      # httpx's 10 s is per phase (connect/write/read/pool): 20 issues × 40 s = 800 s worst case; older = a crashed send


def to_public(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "label": r["label"], "config": json.loads(r["config"]),
            "has_secret": bool(r["secret"]), "secret_hint": key_hint(r["secret"]), "enabled": bool(r["enabled"]),
            "last_test": None if r["last_test_at"] is None else
            {"ok": bool(r["last_test_ok"]), "at": r["last_test_at"], "error": r["last_test_error"]}}


def _rejected() -> NoteError:
    return NoteError(502, "secret_rejected", "the service rejected the saved secret")


def _failed(status: int | None = None, detail: str = "the service could not be reached") -> NoteError:
    return NoteError(502, "send_failed", detail, {"service_status": status} if status else None)


class Connectors:
    def __init__(self, db, notes, transport: httpx.AsyncBaseTransport | None = None):
        self.db, self.notes, self.transport = db, notes, transport     # transport: tests only
        with db.locked():
            db.conn.executescript("""
CREATE TABLE IF NOT EXISTS connectors (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, secret TEXT NOT NULL,
  config TEXT NOT NULL DEFAULT '{}',             -- linear: team_id; github: repos[] (the send allowlist)
  enabled INTEGER NOT NULL DEFAULT 1, last_test_ok INTEGER, last_test_at TEXT, last_test_error TEXT,
  created_at TEXT NOT NULL);""")

    # ---------------------------------------------------------------- storage
    def row(self, cid: str):
        r = self.db.one("SELECT * FROM connectors WHERE id=?", (cid,))
        if r is None:
            raise NoteError(404, "connector_not_found", "connector not found")
        return r

    def listing(self) -> list[dict]:
        return [to_public(r) for r in self.db.all("SELECT * FROM connectors ORDER BY created_at, rowid")]

    @staticmethod
    def _config(kind: str, cfg: dict) -> dict:
        allowed = {"linear": ("team_id",), "github": ("repos", "label")}.get(kind, ())
        if set(cfg) - set(allowed):
            raise NoteError(422, "invalid", f"config for {kind} takes only: {', '.join(allowed) or 'nothing'}")
        if "team_id" in cfg and not (isinstance(cfg["team_id"], str) and TEAM_RE.fullmatch(cfg["team_id"])):
            raise NoteError(422, "invalid", "config.team_id is not a Linear team id")
        if "repos" in cfg:
            repos = cfg["repos"]
            if not (isinstance(repos, list) and all(isinstance(x, str) and REPO_RE.fullmatch(x) and ".." not in x.split("/") and "." not in x.split("/") for x in repos)):
                raise NoteError(422, "invalid", "config.repos must be a list of owner/name")
            if len(repos) > MAX_REPOS:
                raise NoteError(422, "too_long", f"at most {MAX_REPOS} repositories")
            cfg = {**cfg, "repos": list(dict.fromkeys(repos))}
        if "label" in cfg:
            label = cfg["label"].strip() if isinstance(cfg["label"], str) else None
            if label is None or len(label) > 50 or any(c == "," or not c.isprintable() for c in label):
                raise NoteError(422, "invalid", "config.label must be 1 to 50 characters, no commas or control characters")
            cfg = {k: v for k, v in cfg.items() if k != "label"} | ({"label": label} if label else {})
        return cfg

    @staticmethod
    def _secret(kind: str, secret: str) -> str:
        secret = secret.strip()
        if not SECRET_RE[kind].match(secret):
            raise NoteError(422, "invalid", f"that does not look like a {SECRET_WORDS[kind]}")
        return secret

    def create(self, kind: str, label: str | None, secret: str, config: dict) -> dict:
        if self.db.one("SELECT COUNT(*) AS n FROM connectors")["n"] >= MAX_CONNECTORS:
            raise NoteError(422, "too_many", f"at most {MAX_CONNECTORS} connectors")
        cid = ulid()
        self.db.execute("INSERT INTO connectors(id, kind, label, secret, config, created_at) VALUES(?,?,?,?,?,?)",
                        (cid, kind, (label or "").strip()[:80] or DEFAULT_LABEL[kind], self._secret(kind, secret),
                         json.dumps(self._config(kind, config)), now_iso()))
        return to_public(self.row(cid))

    def update(self, cid: str, ch: dict) -> dict:
        r = self.row(cid)
        sets = {}
        if "label" in ch:
            sets["label"] = ch["label"].strip()[:80] or DEFAULT_LABEL[r["kind"]]
        if ch.get("secret"):                     # no secret (or "") keeps the saved one
            sets["secret"] = self._secret(r["kind"], ch["secret"])
        if "config" in ch:
            sets["config"] = json.dumps(self._config(r["kind"], ch["config"]))
        if sets.keys() & {"secret", "config"}:   # a test result of the old secret/config would be a stale tick
            sets |= {"last_test_ok": None, "last_test_at": None, "last_test_error": None}
        if "enabled" in ch:
            sets["enabled"] = int(ch["enabled"])
        if sets:
            self.db.execute(f"UPDATE connectors SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), cid))
        return to_public(self.row(cid))

    def delete(self, cid: str) -> None:
        self.row(cid)
        self.db.execute("DELETE FROM connectors WHERE id=?", (cid,))

    # ---------------------------------------------------------------- egress (the only network code)
    async def _call(self, method: str, url: str, **kw) -> httpx.Response:
        u = urlparse(url)
        if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS:       # a bug, never a user input
            raise NoteError(500, "egress_refused", "host not allowed")
        quiet = _IN_PROXY.set(True)      # the LM proxy's scoped log filter: httpx's INFO line prints the URL (a Slack webhook = the secret)
        try:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=TIMEOUT_SEC,
                                         transport=self.transport) as c:
                resp = await c.request(method, url, **kw)
        except httpx.HTTPError:
            raise _failed() from None                                    # httpx errors can carry the URL (a secret): dropped
        finally:
            _IN_PROXY.reset(quiet)
        if resp.is_redirect:
            raise _failed(resp.status_code, "the service answered with a redirect")
        return resp

    @staticmethod
    def _json(resp: httpx.Response) -> dict:
        try:
            data = resp.json()
        except ValueError:
            data = None
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _http_error(resp: httpx.Response) -> NoteError:
        return _rejected() if resp.status_code in (401, 403) else _failed(resp.status_code, "the service refused the request")

    @staticmethod
    def _gh_headers(r) -> dict:
        return {"Authorization": f"Bearer {r['secret']}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "whisper-asr"}

    async def _post_slack(self, r, target: str, text: str) -> None:
        resp = await self._call("POST", r["secret"], json={"text": text})
        if resp.status_code in (403, 404):                                # revoked / unknown hook
            raise _rejected()
        if resp.status_code != 200 or resp.text.strip() != "ok":
            raise _failed(resp.status_code, "Slack did not accept the message")

    async def _linear_gql(self, r, query: str, variables: dict | None = None) -> dict:
        resp = await self._call("POST", "https://api.linear.app/graphql", json={"query": query, "variables": variables or {}},
                                headers={"Authorization": r["secret"]})        # a personal key is sent as is, no Bearer
        data = self._json(resp)
        errs = data.get("errors")
        if resp.status_code in (401, 403) or (errs and "authentic" in json.dumps(errs).lower()):
            raise _rejected()
        if resp.status_code != 200 or errs or not isinstance(data.get("data"), dict):
            raise _failed(resp.status_code, "Linear refused the request")
        return data["data"]

    async def _make_issue(self, r, target: str, title: str, body: str) -> str:
        if r["kind"] == "linear":
            d = await self._linear_gql(
                r, "mutation($i: IssueCreateInput!){issueCreate(input:$i){success issue{identifier url}}}",
                {"i": {"teamId": target, "title": title, "description": body}})
            ic = d.get("issueCreate") or {}
            if not ic.get("success") or not (ic.get("issue") or {}).get("url"):
                raise _failed(None, "Linear did not create the issue")
            return ic["issue"]["url"]
        payload = {"title": title, "body": body}
        if label := json.loads(r["config"]).get("label"):
            payload["labels"] = [label]
        resp = await self._call("POST", f"https://api.github.com/repos/{target}/issues", json=payload, headers=self._gh_headers(r))
        if resp.status_code != 201:
            raise self._http_error(resp)
        return str(self._json(resp).get("html_url", ""))

    # ---------------------------------------------------------------- test + targets (read-only)
    async def test(self, cid: str) -> dict:
        r = self.row(cid)
        try:
            await self._probe(r)
            ok, err = True, None
        except NoteError as e:
            ok, err = False, e.code
        self.db.execute("UPDATE connectors SET last_test_ok=?, last_test_at=?, last_test_error=? WHERE id=?",
                        (int(ok), now_iso(), err, cid))
        log.info("connector test kind=%s ok=%s", r["kind"], ok)
        return {"ok": ok, "error": err}

    async def _probe(self, r) -> None:
        if r["kind"] == "slack_webhook":     # an empty POST: Slack answers 400 no_text and posts nothing
            resp = await self._call("POST", r["secret"], json={})
            if resp.status_code in (403, 404):
                raise _rejected()
            if not (resp.status_code == 400 and "no_text" in resp.text):
                raise _failed(resp.status_code, "unexpected answer from Slack")
        elif r["kind"] == "linear":
            await self._linear_gql(r, "{viewer{id}}")
        else:           # shortcut: GitHub write access cannot be proven without writing; this checks read + has_issues
            for repo in json.loads(r["config"]).get("repos", []):
                resp = await self._call("GET", f"https://api.github.com/repos/{repo}", headers=self._gh_headers(r))
                if resp.status_code != 200:
                    raise self._http_error(resp)
                if not self._json(resp).get("has_issues"):
                    raise _failed(None, f"{repo} has issues turned off")

    async def targets(self, cid: str) -> list[dict]:
        r = self.row(cid)
        if r["kind"] == "github":
            return [{"id": x, "name": x} for x in json.loads(r["config"]).get("repos", [])]
        if r["kind"] == "linear":
            d = await self._linear_gql(r, "{teams{nodes{id key name}}}")
            return [{"id": t["id"], "name": f"{t['key']} {t['name']}"} for t in (d.get("teams") or {}).get("nodes", [])]
        return []                      # a webhook is one fixed channel

    # ---------------------------------------------------------------- the send
    @staticmethod
    def _check_target(r, target: str) -> None:
        cfg = json.loads(r["config"])
        ok = {"slack_webhook": target == "",
              "linear": bool(target) and target == cfg.get("team_id"), "github": target in cfg.get("repos", [])}[r["kind"]]
        if not ok:
            raise NoteError(422, "target_not_allowed", "that target is not allowed for this connector")

    @staticmethod
    def _check_payload(kind: str, message: str | None, issues: list[dict] | None) -> int:
        if kind == "slack_webhook":
            if issues is not None or not (message or "").strip():
                raise NoteError(422, "invalid", "a Slack send takes a non-empty message")
            if len(message) > MAX_MESSAGE:
                raise NoteError(422, "too_long", f"the message is over {MAX_MESSAGE} characters")
            return 1
        if message is not None or not issues:
            raise NoteError(422, "invalid", "an issue send takes a non-empty issues list")
        if len(issues) > MAX_ISSUES or any(len(i["title"]) > MAX_TITLE or len(i["body"]) > MAX_ISSUE_BODY for i in issues):
            raise NoteError(422, "too_long", f"at most {MAX_ISSUES} issues, titles {MAX_TITLE}, bodies {MAX_ISSUE_BODY} characters")
        if any(not i["title"].strip() for i in issues):
            raise NoteError(422, "invalid", "every issue needs a title")
        return len(issues)

    async def send(self, note_id: str, b: dict) -> dict:
        """The exact previewed payload, once per `client_send_id`: a repeat returns the first result, nothing is re-posted."""
        self.notes._live(note_id)                                     # 404 note_not_found, 409 note_in_trash
        r = self.row(b["connector_id"])
        prior = self.db.one("SELECT * FROM note_sends WHERE client_send_id=?", (b["client_send_id"],))
        if prior is not None and prior["status"] == "sending" and (
                datetime.now(timezone.utc) - datetime.fromisoformat(prior["created_at"])).total_seconds() > STALE_SENDING_SEC:
            self.db.execute("DELETE FROM note_sends WHERE id=?", (prior["id"],))    # orphan of a crash: let the retry run
            prior = None
        if prior is not None:
            return self._replay(prior, note_id, r["id"])
        if not r["enabled"]:
            raise NoteError(409, "connector_off", "this connector is switched off")
        target, issues = b.get("target", ""), b.get("issues")
        self._check_target(r, target)
        count = self._check_payload(r["kind"], b.get("message"), issues)
        if b.get("items") is not None:
            if issues is not None:
                raise NoteError(422, "invalid", "items is for message sends")
            count = b["items"]
        sid = ulid()
        try:                                                           # the unique id also stops a double click racing
            self.db.execute("INSERT INTO note_sends(id, note_id, connector_id, connector_label, connector_kind, kind,"
                            " target, what, count, status, client_send_id, created_at) VALUES(?,?,?,?,?,?,?,?,?,'sending',?,?)",
                            (sid, note_id, r["id"], r["label"], r["kind"], "message" if issues is None else "issues", target,
                             b.get("what"), count, b["client_send_id"], now_iso()))
        except sqlite3.IntegrityError:
            return self._replay(self.db.one("SELECT * FROM note_sends WHERE client_send_id=?", (b["client_send_id"],)),
                                note_id, r["id"])
        try:
            urls, failed, err = await self._run(r, target, b.get("message"), issues)
            if err is not None and not urls:
                raise err
        except BaseException:        # nothing was posted: drop the row so a retry may reuse the id
            # shortcut: a timeout after the service accepted looks like a failure and a retry would double-post; the
            # dialog says "check the channel" on send_failed, upgrade to an 'unknown' state only if this ever bites
            self.db.execute("DELETE FROM note_sends WHERE id=?", (sid,))
            raise
        status = "partial" if failed else "sent"
        self.db.execute("UPDATE note_sends SET status=?, urls=?, failed=?, error_code=? WHERE id=?",
                        (status, json.dumps(urls), json.dumps(failed), err.code if err else None, sid))
        log.info("note send kind=%s status=%s count=%d made=%d", r["kind"], status, count, len(urls))
        return {"status": status, "urls": urls, "failed": failed}

    @staticmethod
    def _replay(prior, note_id: str, connector_id: str) -> dict:
        if prior["note_id"] != note_id or prior["connector_id"] != connector_id:
            raise NoteError(409, "send_id_reused", "that client_send_id belongs to another send")
        if prior["status"] == "sending":
            raise NoteError(409, "send_in_progress", "that send is still running")
        return {"status": prior["status"], "urls": json.loads(prior["urls"]), "failed": json.loads(prior["failed"])}

    async def _run(self, r, target: str, message: str | None, issues: list[dict] | None):
        """(urls made, failed, the first error). Issues go one by one and stop at the first failure (a bad key or a rate
        limit would repeat); the rest are listed as not_attempted."""
        if issues is None:
            await self._post_slack(r, target, message)
            return [], [], None
        urls, failed, err = [], [], None
        for i, it in enumerate(issues):
            if err is not None:
                failed.append({"index": i, "code": "not_attempted"})
                continue
            try:
                urls.append(await self._make_issue(r, target, it["title"], it["body"]))
            except NoteError as e:
                err = e
                failed.append({"index": i, "code": e.code})
        return urls, failed, err
