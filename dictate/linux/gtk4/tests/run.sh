#!/bin/sh
# Every GTK 4 Whisper Dictate suite, in the test image (make dictate-linux-gtk4-test). Read-only mount of dictate/ at /d.
set -e
here=$(dirname "$0")
for suite in test_pure.py test_tls_live.py test_bus.py test_controller.py test_render.py; do
  if [ -f "$here/$suite" ]; then
    echo "== $suite"
    python3 -I -B -W ignore::DeprecationWarning "$here/$suite"
  fi
done
echo "== smoke_app.sh"
sh "$here/smoke_app.sh"
