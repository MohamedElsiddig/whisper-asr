#!/bin/sh
# Install / refresh the host helper as a **user service**, so it comes back after a reboot.
#
# The helper is a plain host process (worker/host-helper.sh); the app container has a restart policy but
# the helper does not. This writes ~/.config/systemd/user/whisper-asr-helper.service, enables it and starts
# it. No sudo, no system-wide install. On a machine without a user systemd it writes an XDG autostart
# entry instead (also no sudo).
#
#   sh scripts/install-helper-service.sh          install/enable/restart
#   sh scripts/install-helper-service.sh --status status of the unit (or the autostart file)
#   sh scripts/install-helper-service.sh --stop   stop it but keep it enabled for the next login
#   sh scripts/install-helper-service.sh --remove stop + disable + remove the unit/autostart entry
#
# Idempotent: safe to run from `make up` every time.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SELF="$ROOT/scripts/install-helper-service.sh"
HELPER="$ROOT/worker/host-helper.sh"
UNIT_NAME="whisper-asr-helper.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT="$UNIT_DIR/$UNIT_NAME"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
AUTOSTART="$AUTOSTART_DIR/whisper-asr-helper.desktop"
MODE="${1:-install}"

have_systemd() {
  command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1
}

write_unit() {
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT.tmp.$$" <<EOF
[Unit]
Description=Whisper ASR host helper (This machine bridge for the app)
After=default.target

[Service]
Type=simple
WorkingDirectory=$ROOT
ExecStart=/bin/sh $HELPER run
Restart=on-failure
RestartSec=3
StartLimitIntervalSec=60
StartLimitBurst=5
Environment=PATH=/usr/local/bin:/usr/bin:/bin
Environment=HOME=$HOME

[Install]
WantedBy=default.target
EOF
  mv "$UNIT.tmp.$$" "$UNIT"
  systemctl --user daemon-reload
}

# The helper is a systemd *user* service, so it can start without the session's display variables (that is how a
# Start from the dictation card after a reboot ended up with no window). Importing them into the user manager's
# environment means a freshly (re)started helper already has them; worker/dictate-install.sh also discovers the
# session on its own, so this is the cheap first half, not the only half. No sudo, no root, no new unit setting:
# only the variables that exist in *this* process are imported, and a failure here never fails the install.
import_session_env() {
  _vars=""
  if [ -n "${DISPLAY:-}" ]; then _vars="DISPLAY"; fi
  if [ -n "${WAYLAND_DISPLAY:-}" ]; then _vars="${_vars:+$_vars }WAYLAND_DISPLAY"; fi
  if [ -n "${XDG_CURRENT_DESKTOP:-}" ]; then _vars="${_vars:+$_vars }XDG_CURRENT_DESKTOP"; fi
  if [ -z "$_vars" ]; then
    echo "host helper: no session display to import (the helper finds the session when it starts the app)"
    return 0
  fi
  # $_vars is deliberately unquoted: it is a fixed list of variable names, never user input.
  if systemctl --user import-environment $_vars >/dev/null 2>&1; then
    echo "host helper: imported $_vars into the user session (the helper can start the app after a reboot)"
  else
    echo "host helper: could not import $_vars (not fatal; the helper finds the session when it starts the app)"
  fi
  return 0
}

write_autostart() {
  mkdir -p "$AUTOSTART_DIR"
  # Escape single quotes for the sh -c argument (the repo path normally has none).
  _h=$(printf '%s' "$HELPER" | sed "s/'/'\\\\''/g")
  cat > "$AUTOSTART.tmp.$$" <<EOF
[Desktop Entry]
Type=Application
Name=Whisper ASR helper
Comment=Starts the host helper that lets the app manage this machine
Exec=/bin/sh -c 'sh '$_h' start'
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF
  mv "$AUTOSTART.tmp.$$" "$AUTOSTART"
}

stop_helper() {
  if have_systemd; then
    systemctl --user stop "$UNIT_NAME" >/dev/null 2>&1 || true
  fi
  sh "$HELPER" stop >/dev/null 2>&1 || true
}

case "$MODE" in
  install)
    if have_systemd; then
      write_unit
      systemctl --user enable "$UNIT_NAME" >/dev/null
      # Before the start: the unit inherits the manager's environment, so this is what a fresh helper sees.
      import_session_env
      # Stop the ad-hoc helper first, then let the unit own it (one helper only).
      stop_helper
      systemctl --user start "$UNIT_NAME"
      rm -f "$AUTOSTART" 2>/dev/null || true
      echo "host helper: enabled as a user service ($UNIT_NAME)"
      systemctl --user --no-pager --lines=0 status "$UNIT_NAME" 2>/dev/null | head -3 || true
    else
      write_autostart
      sh "$HELPER" start >/dev/null 2>&1 || true
      echo "host helper: no user systemd; wrote the XDG autostart entry instead"
    fi
    ;;
  --status)
    if have_systemd && [ -f "$UNIT" ]; then
      systemctl --user --no-pager status "$UNIT_NAME" 2>&1 | head -12
    elif [ -f "$AUTOSTART" ]; then
      echo "autostart entry: $AUTOSTART"
    else
      echo "host helper: not installed as a service/autostart (run $SELF)"
    fi
    ;;
  --stop)
    stop_helper
    echo "host helper: stopped (still enabled for the next login)"
    ;;
  --remove)
    stop_helper
    if have_systemd; then
      systemctl --user disable "$UNIT_NAME" >/dev/null 2>&1 || true
    fi
    rm -f "$UNIT" "$AUTOSTART"
    if have_systemd; then systemctl --user daemon-reload; fi
    echo "host helper: service/autostart removed"
    ;;
  *)
    echo "usage: $0 [--status|--stop|--remove]" >&2
    exit 2
    ;;
esac
