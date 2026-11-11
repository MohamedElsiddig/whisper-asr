#!/bin/sh
# Rebuild dictate_gtk4/gtk3_helpers.py from the GTK 3 script (pure functions only; line ranges by marker, not number).
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
src="$here/../whisper-dictate"
out="$here/dictate_gtk4/gtk3_helpers.py"
range() { awk -v a="$1" -v b="$2" 'index($0,a)==1{on=1} on&&index($0,b)==1{exit} on{print}' "$src"; }
{
  cat "$here/tools/gtk3_helpers_head.txt"
  echo
  range 'def short_source_name(' '# -- 62e: launch at login'
  range 'AUTOSTART_FILE = ' '# -- 62f: restore clipboard'
  range 'DESKTOP_KEYS = ' 'def find_headless_script('
  range 'DICTATE_INFO_PATH = ' 'LISTENER_STATES = '; echo; echo
  range 'def app_json(' '# --------------------------------------------------------------------------- settings window'
  echo; echo; echo '@dataclasses.dataclass'
  range 'class PillModel:' 'def disc_radius('
  range 'def host_port(' 'def source_host('
  range 'def short_model(' '# --------------------------------------------------------------------------- #62 /'
  range 'def pill_model(' 'DESKTOP_KEYS = '
  range 'def source_host(' 'def tray_status('
  range '# -- #61b: the text model picker' '# -- 62a: the tray menu'
} > "$out"
python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$out"
echo "wrote $out"
