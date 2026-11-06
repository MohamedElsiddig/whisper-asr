"""QA (P11 S1b, independent): the REAL add-on and weights, in a fresh interpreter (other worker tests put fake modules
in sys.modules), skipped when either is not on this machine. A real load from the local folder; silence and a
tiny clip give no segments; noise across three 120 s windows (two merges) does not crash and keeps segments ordered.

    ~/whisper-env/bin/python -I -B -m unittest discover -s worker
"""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.expanduser("~/.lmstudio/models")
ENV = os.path.join(os.path.dirname(HERE), ".worker-env", "parakeet")
REAL = (os.path.isdir(os.path.join(ENV, "parakeet_mlx"))
        and os.path.isfile(os.path.join(ROOT, "mlx-community", "parakeet-tdt-0.6b-v2", "model.safetensors")))

SCRIPT = r"""
import os, sys, numpy as np
sys.path.insert(0, sys.argv[1])
import worker as w
model = w.ModelState._load_parakeet(w.path_for(w.PARAKEET_ID))
assert w.parakeet_segments(model, np.zeros(16000 * 130, dtype=np.float32)) == []
assert w.parakeet_segments(model, np.zeros(10, dtype=np.float32)) == []
rng = np.random.default_rng(0)
segs = w.parakeet_segments(model, (rng.standard_normal(16000 * 250) * 0.01).astype(np.float32))
assert all(a["start"] <= b["start"] for a, b in zip(segs, segs[1:])), segs
print("OK", len(segs))
"""


@unittest.skipUnless(REAL, "Parakeet add-on and weights are not on this machine")
class RealParakeet(unittest.TestCase):
    def test_real_model_in_a_fresh_interpreter(self):
        env = {**os.environ, "WORKER_TOKEN": "qa-throwaway-token-0123456789", "MODELS_ROOT": ROOT,
               "WORKER_DATA_DIR": os.path.join(os.environ.get("TMPDIR", "/tmp"), "qa-parakeet-data")}
        r = subprocess.run([sys.executable, "-I", "-B", "-c", SCRIPT, HERE], env=env, capture_output=True,
                           text=True, timeout=300, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn("OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
