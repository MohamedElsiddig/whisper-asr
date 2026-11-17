"""Stand-in text model for the owner-test copy (used only while scripts/seed_owner_tests.py seeds drafts).

Why: LM Studio had no model loaded and seeding must not load/unload models. It answers the notes-draft request with the
owner's own lines (first ones as notes; lines with "I'll / I will / سأ" as to-dos), refs copied from the line prefix.
shortcut: no summary/email support (returns an error 400), so the real model is still needed for those tester steps.
"""
import json, re
from http.server import BaseHTTPRequestHandler, HTTPServer

LINE = re.compile(r"^\[([^\]]+)\] (?:[^:\n]{1,40}: )?(.+)$")
TODO = re.compile(r"\b(I'll|I will|I'm going to|let me)\b|سأ|سوف", re.I)


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self._send(200, {"data": [{"id": "ownertest-standin", "object": "model"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        msgs = req.get("messages", [])
        system = next((m["content"] for m in msgs if m["role"] == "system"), "")
        user = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "OWNER of a recording said" not in system:
            return self._send(400, {"error": {"message": "stand-in only drafts notes"}})
        rows = [m.groups() for m in map(LINE.match, user.splitlines()) if m]
        notes = [{"text": t[:140], "ref": r} for r, t in rows[:4]]
        todos = [{"text": t[:140], "ref": r} for r, t in rows if TODO.search(t)][:4]
        self._send(200, {"id": "x", "object": "chat.completion", "model": "ownertest-standin", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant",
             "content": json.dumps({"notes": notes, "todos": todos})}}]})

    def log_message(self, *a):
        pass


HTTPServer(("0.0.0.0", 8000), H).serve_forever()
