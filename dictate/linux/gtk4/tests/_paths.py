"""Put dictate/linux (the shared core) and dictate/linux/gtk4 (the package) on sys.path; point XDG dirs at a temp HOME."""
import os
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
GTK4 = os.path.dirname(TESTS)
LINUX = os.path.dirname(GTK4)
DICTATE = os.path.dirname(LINUX)
TESTDATA = os.path.join(DICTATE, "testdata")

for path in (GTK4, LINUX):
    if path not in sys.path:
        sys.path.insert(0, path)

_HOME = tempfile.mkdtemp(prefix="wd4-home-")
os.environ["HOME"] = _HOME
for var, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_STATE_HOME", ".local/state"),
                 ("XDG_DATA_HOME", ".local/share"), ("XDG_CACHE_HOME", ".cache")):
    os.environ[var] = os.path.join(_HOME, sub)
os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.mkdtemp(prefix="wd4-run-"))
os.chmod(os.environ["XDG_RUNTIME_DIR"], 0o700)


def load_json(name):
    import json
    with open(os.path.join(TESTDATA, name), encoding="utf-8") as handle:
        return json.load(handle)
