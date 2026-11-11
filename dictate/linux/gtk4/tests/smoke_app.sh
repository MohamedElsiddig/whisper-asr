#!/bin/sh
# Start the real app (launcher → Adw.Application → controller, socket, tray, portal probe) on a private bus and a
# private broadwayd, ask it for its status over the command socket, open Settings and History by verb, then --quit.
# No dictate.conf: the Welcome window opens. Exit 0 = the whole start-up path ran without a traceback.
set -e
if [ -z "$WD4_SMOKE_BUS" ]; then
  WD4_SMOKE_BUS=1 exec dbus-run-session -- sh "$0" "$@"
fi
here=$(cd "$(dirname "$0")" && pwd)
launcher="$here/../../whisper-dictate-gtk4"
export HOME=$(mktemp -d) XDG_RUNTIME_DIR=$(mktemp -d) GDK_BACKEND=broadway BROADWAY_DISPLAY=:77
chmod 700 "$XDG_RUNTIME_DIR"
gtk4-broadwayd :77 >/dev/null 2>&1 &
bw=$!
sleep 0.7
python3 -I -B -W ignore "$launcher" --version
log=$HOME/app.log
python3 -I -B -W ignore "$launcher" >"$log" 2>&1 &
app=$!
for i in 1 2 3 4 5 6 7 8 9 10; do
  sleep 0.5
  if python3 -I -B -W ignore "$launcher" --settings 2>/dev/null; then break; fi
done
python3 -I -B -c "
import sys; sys.path.insert(0, '$here/../..')
import dictate_core as c, json
reply = c.send_verb('status'); print('status', reply); d = json.loads(reply)
assert d['app'] == 'gtk4' and d['state'] in ('idle', 'first-run'), d"
python3 -I -B -W ignore "$launcher" --history
sleep 1
python3 -I -B -W ignore "$launcher" --quit
for i in 1 2 3 4 5 6 7 8 9 10; do
  sleep 0.3
  kill -0 $app 2>/dev/null || break
done
if kill -0 $app 2>/dev/null; then echo "the app did not quit"; kill $app; cat "$log"; kill $bw; exit 1; fi
kill $bw 2>/dev/null || true
if grep -q Traceback "$log"; then cat "$log"; exit 1; fi
echo "smoke: start, status, settings, history, quit — OK"
