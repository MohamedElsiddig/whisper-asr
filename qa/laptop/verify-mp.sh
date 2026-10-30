#!/usr/bin/env bash
# L7 — verify MP (the LM Studio conversation proxy, :10320) on the live laptop app against the laptop's LM Studio.
# Prints PASS/FAIL lines and numbers only: never a prompt, an answer, a model name, an address, the proxy key or the
# LM Studio token.
#
#   Needs bash 4.4+ (arrays, PIPESTATUS, <<<; not sh-compatible). Run from the repo root after the RV entry's deploy:
#     bash qa/laptop/verify-mp.sh
#   QA_PASSWORD=<access password> if the app has one.
#   The proxy key: if none exists yet, turning the proxy on creates one (used here, then the proxy is put back as it
#   was). If one exists (Home Assistant may be using it), set QA_PROXY_KEY=<key>, or ROTATE_KEY=1 to let the script
#   rotate it (then Home Assistant needs the new key from the console). QA_MODEL=<LM Studio model id> picks the chat
#   model (default: the first listed model whose id does not contain "embed").
#
# What it does: checks the proxy port is published; turns the proxy on (switches off: MCP, load/unload); from the
# host lists the models through the published port; from inside the app container streams a chat with a tool call,
# a Responses call with a tool call plus a previous_response_id follow-up, a Responses call with a `type: "mcp"` tool
# (must be forwarded without it), an Anthropic Messages stream with a tool; checks blocked routes (load with the
# switch off, download, delete, /api/v1/chat, embeddings), a wrong key (401), the self-test, the port refusals (1234
# and the Wording URL's port) in the deployed code, a key rotation (only when allowed), that no prompt marker or key
# reaches `docker logs`, and that turning it off frees the port. The EXIT trap puts every proxy setting back.
# RESULT PASS is printed only when main exited 0 and no output line starts with FAIL.
set -u
cd "$(dirname "$0")/../.." || exit 2
APP=whisper-asr-app-1
PORT=$(sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null)
PORT=${PORT:-9000}
URL="http://127.0.0.1:$PORT"
AUTH=()
[ -n "${QA_PASSWORD:-}" ] && AUTH=(-u "qa:$QA_PASSWORD")
FAILS=0
STARTED=$(date -u +%Y-%m-%dT%H:%M:%S)
ORIG=""
KEY=""
MARK="QAMP$(date +%s)$$"          # unique text placed in every prompt; must never reach a log

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
api() { curl -s "${AUTH[@]}" -H 'content-type: application/json' "$@"; }
# JSON is read inside the app container (nothing installed on the host)
py() { local code=$1; shift; docker exec -i "$APP" python -c "$code" "$@"; }
jget() { py 'import json,sys
o=json.load(sys.stdin)
for k in sys.argv[1].split("."): o=o.get(k) if isinstance(o, dict) else None
print("" if o is None else (json.dumps(o) if isinstance(o, (dict, list, bool)) else o))' "$1"; }
put_key() { docker exec -i "$APP" sh -c 'umask 077; cat > /tmp/qa-mp-key' <<<"$1"; }

restore() {
  if [ -n "$ORIG" ]; then
    echo "$ORIG" | py 'import json,sys
o=json.load(sys.stdin)
print(json.dumps({k: o[k] for k in ("allow_mcp","allow_load","model_mode","model","allow","allow_any","enabled")}))' \
      | api -X PATCH -o /dev/null -d @- "$URL/api/lm-proxy"
  fi
  docker exec "$APP" rm -f /tmp/qa-mp-key /tmp/qa-mp-check.py 2>/dev/null
}

main() {
trap restore EXIT

# ---- 1. the published port and the current state (kept for the trap)
ORIG=$(api "$URL/api/lm-proxy")
PPORT=$(echo "$ORIG" | jget port)
if [ -z "$PPORT" ]; then fail "GET /api/lm-proxy (is MP deployed?)"; return 1; fi
pub=$(docker port "$APP" "$PPORT/tcp" 2>/dev/null | wc -l)
[ "$pub" -ge 1 ] && pass "proxy port published: bindings=$pub" || fail "proxy port not published (recreate with the COMPOSE_FILE override)"
had_key=$(echo "$ORIG" | jget key.set)

# ---- 2. on, with every switch off
st=$(api -X PATCH "$URL/api/lm-proxy" -d '{"enabled":true,"allow_mcp":false,"allow_load":false,"model_mode":"passthrough"}')
state=$(echo "$st" | jget state)
[ "$state" = listening ] && pass "proxy listening" || fail "proxy state=$state reason=$(echo "$st" | jget reason)"
new=$(echo "$st" | jget key)
case "$new" in lmp_*) KEY=$new ;; esac
if [ -z "$KEY" ] && [ -n "${QA_PROXY_KEY:-}" ]; then KEY=$QA_PROXY_KEY; fi
if [ -z "$KEY" ] && [ "${ROTATE_KEY:-0}" = 1 ]; then
  KEY=$(api -X POST "$URL/api/lm-proxy/key" | jget key); echo "INFO key rotated: update Home Assistant with the new key"
fi
if [ -z "$KEY" ]; then fail "a proxy key already exists: set QA_PROXY_KEY=<key> or ROTATE_KEY=1"; return 1; fi
put_key "$KEY"
echo "$st" | py 'import json,sys
o=json.load(sys.stdin); u=o["upstream"]
print("INFO upstream token_set=%s token_applies=%s warnings=%d" % (u["token_set"], u["token_applies"], len(o["warnings"])))'

# ---- 3. from the host through the published port
bind=$(echo "$st" | jget bind); case "$bind" in ""|0.0.0.0|"::") bind=127.0.0.1 ;; esac
code=$(printf 'Authorization: Bearer %s' "$KEY" | curl -s -o /tmp/qa-mp-models.$$ -w '%{http_code}' -H @- \
  "http://$bind:$PPORT/v1/models")
n=$(py 'import json,sys
try: print(len(json.load(sys.stdin).get("data") or []))
except ValueError: print(0)' </tmp/qa-mp-models.$$ 2>/dev/null)
rm -f /tmp/qa-mp-models.$$
[ "$code" = 200 ] && [ "${n:-0}" -gt 0 ] && pass "host /v1/models: status=200 models=$n" \
  || fail "host /v1/models: status=$code models=${n:-0} (403 = add this host to the allowlist)"

# ---- 4. the conversation checks, from inside the container (loopback is always allowed)
docker exec -i "$APP" sh -c 'cat > /tmp/qa-mp-check.py' <<'PY'
import asyncio, json, os, sys, time
import httpx

PORT, MARK = int(sys.argv[1]), sys.argv[2]
KEY = open("/tmp/qa-mp-key").read().strip()
H = {"Authorization": f"Bearer {KEY}"}
bad = []

def out(ok, text):
    print(("PASS " if ok else "FAIL ") + text)
    if not ok:
        bad.append(text)

TOOL = {"type": "function", "function": {"name": "HassTurnOn", "description": "Turn on a device",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}
RTOOL = {"type": "function", "name": "HassTurnOn", "description": "Turn on a device",
         "parameters": TOOL["function"]["parameters"]}

async def stream(c, path, body, headers=H):
    t0 = time.monotonic(); first = None; chunks = 0; data = b""
    async with c.stream("POST", path, json=body, headers=headers) as r:
        async for part in r.aiter_raw():
            if first is None:
                first = int((time.monotonic() - t0) * 1000)
            chunks += 1; data += part
        return r.status_code, r.headers, chunks, first, data, int((time.monotonic() - t0) * 1000)

async def main():
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}", timeout=180) as c:
        r = await c.get("/v1/models", headers=H)
        ids = [m.get("id") for m in (r.json().get("data") or [])] if r.status_code == 200 else []
        out(r.status_code == 200 and ids, f"/v1/models status={r.status_code} models={len(ids)}")
        want = os.environ.get("QA_MODEL")
        model = want if want in ids else next((i for i in ids if "embed" not in i.lower()), None)
        if model is None:
            out(False, "no chat model listed"); return
        print(f"INFO chat model index={ids.index(model)} of {len(ids)}")
        user = f"Turn on the kitchen light. {MARK}"
        # chat, streamed, tool call
        s, h, n, fb, data, ms = await stream(c, "/v1/chat/completions", {
            "model": model, "stream": True, "tools": [TOOL], "tool_choice": "required",
            "messages": [{"role": "user", "content": user}]})
        tools = data.count(b'"tool_calls"')
        out(s == 200 and b"[DONE]" in data and n > 1,
            f"chat stream status={s} chunks={n} first_byte_ms={fb} ms={ms} done={b'[DONE]' in data}")
        out(tools > 0, f"chat tool call deltas={tools}")
        # responses, streamed, tool call, then a previous_response_id follow-up
        s, h, n, fb, data, ms = await stream(c, "/v1/responses", {
            "model": model, "stream": True, "tools": [RTOOL], "tool_choice": "required", "input": user})
        rid = None
        for line in data.split(b"\n"):
            if line.startswith(b"data: ") and b"response.created" in line:
                try: rid = json.loads(line[6:])["response"]["id"]
                except (ValueError, KeyError, TypeError): pass
        fcalls = data.count(b"function_call")
        out(s == 200 and n > 1 and rid, f"responses stream status={s} chunks={n} first_byte_ms={fb} ms={ms} id={'yes' if rid else 'no'}")
        out(fcalls > 0, f"responses function_call events={fcalls}")
        if rid:
            r = await c.post("/v1/responses", headers=H, json={"model": model, "previous_response_id": rid,
                                                               "input": f"Now say done. {MARK}"})
            out(r.status_code == 200, f"responses previous_response_id follow-up status={r.status_code}")
        # an outside MCP tool is forwarded without it (switch off)
        r = await c.post("/v1/responses", headers=H, json={"model": model, "input": f"Say hi. {MARK}", "tools": [
            {"type": "mcp", "server_label": "qa", "server_url": "http://192.0.2.1/mcp", "require_approval": "never"}]})
        out(r.status_code == 200 and r.headers.get("x-proxy-mcp-removed") == "1",
            f"responses with an mcp tool: status={r.status_code} mcp_removed={r.headers.get('x-proxy-mcp-removed')}")
        # anthropic messages, streamed, tool
        s, h, n, fb, data, ms = await stream(c, "/v1/messages", {
            "model": model, "max_tokens": 200, "stream": True, "messages": [{"role": "user", "content": user}],
            "tools": [{"name": "HassTurnOn", "description": "Turn on a device",
                       "input_schema": TOOL["function"]["parameters"]}]},
            headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"})
        out(s == 200 and b"message_stop" in data, f"messages stream status={s} chunks={n} first_byte_ms={fb} ms={ms}")
        print(f"INFO messages tool_use blocks={data.count(b'tool_use')}")
        # blocked
        for method, path, code in (("POST", "/api/v1/models/load", "load_disabled"),
                                   ("POST", "/api/v1/models/download", "blocked"),
                                   ("POST", "/api/v1/chat", "blocked"), ("DELETE", "/v1/models", "blocked"),
                                   ("POST", "/v1/embeddings", "blocked"), ("GET", "/v1/responses/x", "blocked")):
            r = await c.request(method, path, headers=H, json={"model": model} if method == "POST" else None)
            body = r.text
            out(r.status_code == 404 and code in body, f"{method} {path} -> {r.status_code} {code}")
        r = await c.get("/v1/models", headers={"Authorization": "Bearer lmp_wrong"})
        out(r.status_code == 401, f"wrong key -> {r.status_code}")

asyncio.run(main())
sys.exit(1 if bad else 0)
PY
docker exec -e QA_MODEL="${QA_MODEL:-}" "$APP" python /tmp/qa-mp-check.py "$PPORT" "$MARK" || fail "conversation checks (see the FAIL lines above)"

# ---- 5. self-test
api -X POST "$URL/api/lm-proxy/test" | py 'import json,sys
o=json.load(sys.stdin)
ok=o["listening"] and o["upstream_ok"]
print(("PASS" if ok else "FAIL") + " self-test listening=%s upstream_ok=%s models=%d auth=%s latency_ms=%s" % (
  o["listening"], o["upstream_ok"], len(o["models"]), o["auth"], o["latency_ms"]))
sys.exit(0 if ok else 1)' || fail "self-test"

# ---- 6. port refusals in the deployed code (1234 and the Wording URL's port; the live port is never changed)
echo "$st" | py 'import json,sys
from whisper_app.config import Settings
from whisper_app.lm_proxy import LmProxyManager, ProxyLimits
from whisper_app.wyoming_listeners import NetConfig
host=json.load(sys.stdin)["upstream"]["base_url"] or "host.docker.internal:1234"
base="http://%s/v1" % host
class T:
    def lmstudio_base_url(self): return base
probe=LmProxyManager(read_setting=lambda k,d=None: d, write_setting=lambda k,v: None,
                     net=NetConfig.from_settings(Settings()), limits=ProxyLimits(), text_models=T())
bad=0
for p in sorted({1234, probe.wording_port()}):
    probe.limits=ProxyLimits(port=p)
    r=probe.port_reason()
    print(("PASS" if r=="port_is_lmstudio" else "FAIL") + " port %d refused: %s" % (p, r))
    bad+= r!="port_is_lmstudio"
sys.exit(1 if bad else 0)' || fail "port refusals"

# ---- 7. key rotation (only for a key this script created, or with ROTATE_KEY=1)
if [ "$had_key" = false ] || [ "${ROTATE_KEY:-0}" = 1 ]; then
  newkey=$(api -X POST "$URL/api/lm-proxy/key" | jget key)
  old=$(docker exec "$APP" python -c "import httpx;print(httpx.get('http://127.0.0.1:$PPORT/v1/models',headers={'Authorization':'Bearer '+open('/tmp/qa-mp-key').read().strip()}).status_code)")
  put_key "$newkey"
  nw=$(docker exec "$APP" python -c "import httpx;print(httpx.get('http://127.0.0.1:$PPORT/v1/models',headers={'Authorization':'Bearer '+open('/tmp/qa-mp-key').read().strip()}).status_code)")
  [ "$old" = 401 ] && [ "$nw" = 200 ] && pass "key rotate: old=401 new=200" || fail "key rotate: old=$old new=$nw"
  KEY=$newkey
else
  echo "SKIP key rotate (an existing key; ROTATE_KEY=1 to include it)"
fi

# ---- 8. nothing sensitive in the logs
logs=$(docker logs --since "${STARTED}Z" "$APP" 2>&1)
lines=$(grep -c 'lmproxy req=' <<<"$logs")
leak=0
grep -qF "$MARK" <<<"$logs" && leak=$((leak + 1))
grep -qF "$KEY" <<<"$logs" && leak=$((leak + 1))
[ "$lines" -gt 0 ] && [ "$leak" -eq 0 ] && pass "logs: lmproxy lines=$lines leaked=$leak" || fail "logs: lmproxy lines=$lines leaked=$leak"

# ---- 9. off frees the port (only when it was off before; else the trap leaves it on)
if [ "$(echo "$ORIG" | jget enabled)" = false ]; then
  api -X PATCH -o /dev/null "$URL/api/lm-proxy" -d '{"enabled":false}'
  freed=$(docker exec "$APP" python -c "import socket
s=socket.socket(); s.settimeout(2)
print('refused' if s.connect_ex(('127.0.0.1',$PPORT)) else 'open')")
  [ "$freed" = refused ] && pass "off frees the port" || fail "off frees the port: $freed"
fi
[ "$FAILS" -eq 0 ]
}

OUT=$(mktemp) || exit 2
main "$@" 2>&1 | tee "$OUT"
rc=${PIPESTATUS[0]}
nfail=$(grep -c '^FAIL' "$OUT")
rm -f "$OUT"
if [ "$rc" -eq 0 ] && [ "$nfail" -eq 0 ]; then echo "RESULT PASS"; exit 0; fi
echo "RESULT FAIL ($nfail FAIL lines, exit $rc)"
exit 1
