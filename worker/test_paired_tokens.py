"""Tests for worker/paired_tokens.py (stdlib only, no mlx; runs anywhere):

    python3 -m unittest worker/test_paired_tokens.py     (Docker: make worker-pair-test is not needed, see Makefile)
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paired_tokens as pt  # noqa: E402

TOKEN = "A" * 43
OTHER = "B" * 43


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="paired-test-")
        self.path = os.path.join(self.dir, "worker", pt.FILE_NAME)


class StoreTests(Base):
    def test_only_a_hash_is_stored_and_the_file_is_private(self):
        entry = pt.add(self.path, "laptop", TOKEN, ["192.168.1.50"])
        with open(self.path) as fh:
            raw = fh.read()
        self.assertNotIn(TOKEN, raw)
        self.assertIn(pt.hash_token(TOKEN), raw)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)
        self.assertTrue(entry["id"].startswith("p_") and len(entry["id"]) == 10)
        self.assertEqual(json.loads(raw)["lan"], {"bind": "0.0.0.0", "port": 9002})

    def test_the_same_label_replaces_its_entry(self):
        pt.add(self.path, "laptop", TOKEN)
        pt.add(self.path, "laptop", OTHER)
        data, err = pt.load(self.path)
        self.assertIsNone(err)
        self.assertEqual(len(data["apps"]), 1)
        self.assertIsNone(pt.match(data, TOKEN))
        self.assertIsNotNone(pt.match(data, OTHER))

    def test_two_apps_are_independent_and_revoke_removes_one(self):
        a = pt.add(self.path, "one", TOKEN)
        pt.add(self.path, "two", OTHER)
        gone = pt.revoke(self.path, a["id"])
        self.assertEqual([g["label"] for g in gone], ["one"])
        data, _ = pt.load(self.path)
        self.assertIsNone(pt.match(data, TOKEN))
        self.assertIsNotNone(pt.match(data, OTHER))
        self.assertEqual(pt.revoke(self.path, "no-such"), [])
        self.assertEqual(len(pt.revoke(self.path, "two")), 1)         # by label
        self.assertEqual(pt.load(self.path)[0]["apps"], [])

    def test_allow_from_pins_the_source_but_loopback_always_passes(self):
        pt.add(self.path, "laptop", TOKEN, ["192.168.1.50"])
        data, _ = pt.load(self.path)
        self.assertIsNotNone(pt.match(data, TOKEN, "192.168.1.50"))
        self.assertIsNone(pt.match(data, TOKEN, "192.168.1.99"))
        self.assertIsNotNone(pt.match(data, TOKEN, "127.0.0.1"))
        pt.add(self.path, "free", OTHER)                               # no allow_from: any address
        data, _ = pt.load(self.path)
        self.assertIsNotNone(pt.match(data, OTHER, "10.9.9.9"))

    def test_bad_token_and_short_token(self):
        pt.add(self.path, "laptop", TOKEN)
        data, _ = pt.load(self.path)
        self.assertIsNone(pt.match(data, ""))
        self.assertIsNone(pt.match(data, TOKEN + "x"))
        with self.assertRaises(ValueError):
            pt.add(self.path, "x", "short")
        with self.assertRaises(ValueError):
            pt.add(self.path, " ", TOKEN)

    def test_a_corrupt_file_is_no_paired_apps_not_a_crash(self):
        os.makedirs(os.path.dirname(self.path))
        for junk in ("{not json", "[]", '{"apps": [{"sha256": "short"}]}', '{"lan": {"port": 99999}}'):
            with open(self.path, "w") as fh:
                fh.write(junk)
            data, err = pt.load(self.path)
            self.assertEqual(data["apps"], [])
            self.assertTrue(err, junk)
        store = pt.PairedStore(self.path)
        self.assertEqual(store.refresh()["apps"], [])
        self.assertTrue(store.error)
        pt.add(self.path, "laptop", TOKEN)                              # add heals a corrupt file
        self.assertEqual(len(pt.load(self.path)[0]["apps"]), 1)

    def test_store_reloads_when_the_file_changes_and_closes_on_removal(self):
        store = pt.PairedStore(self.path)
        self.assertEqual(store.refresh()["apps"], [])                    # no file yet
        self.assertIsNone(store.match(TOKEN))
        pt.add(self.path, "laptop", TOKEN)
        self.assertIsNotNone(store.match(TOKEN))
        pt.revoke(self.path, "laptop")
        self.assertIsNone(store.match(TOKEN))
        os.unlink(self.path)
        self.assertEqual(store.refresh()["apps"], [])

    def test_port_and_bind_can_be_set(self):
        pt.add(self.path, "laptop", TOKEN, port=9102, bind="127.0.0.1")
        self.assertEqual(pt.load(self.path)[0]["lan"], {"bind": "127.0.0.1", "port": 9102})

    def test_the_lan_port_cannot_move_while_other_apps_are_paired(self):
        pt.add(self.path, "one", TOKEN, port=9002)
        with self.assertRaises(ValueError):
            pt.add(self.path, "two", OTHER, port=9102)
        with self.assertRaises(ValueError):
            pt.add(self.path, "two", OTHER, bind="127.0.0.1")
        self.assertEqual(len(pt.load(self.path)[0]["apps"]), 1)           # nothing was written
        pt.add(self.path, "two", OTHER, port=9002)                          # the same port is fine
        with self.assertRaises(ValueError):                                 # "two" is still there
            pt.add(self.path, "one", TOKEN, port=9102)
        pt.revoke(self.path, "two")
        pt.add(self.path, "one", TOKEN, port=9102)                          # alone, an app may move it
        self.assertEqual(pt.load(self.path)[0]["lan"]["port"], 9102)

    def test_the_store_notices_a_replaced_file_of_the_same_size_and_time(self):
        pt.add(self.path, "one", TOKEN)
        store = pt.PairedStore(self.path)
        self.assertIsNotNone(store.match(TOKEN))
        st = os.stat(self.path)
        other_path = self.path + ".new"
        pt.add(other_path, "one", OTHER)                                    # same shape, different token
        os.utime(other_path, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(other_path, self.path)
        self.assertIsNone(store.match(TOKEN))
        self.assertIsNotNone(store.match(OTHER))

    def test_the_marker_the_agent_greps_for_exists(self):
        self.assertEqual(pt.PAIRED_TOKENS_VERSION, 1)


class CliTests(Base):
    def run_cli(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "paired_tokens.py"),
                               "--data-dir", os.path.dirname(self.path), *args],
                              input=stdin, capture_output=True, text=True, timeout=30)

    def test_add_reads_the_token_from_stdin_and_never_prints_it(self):
        r = self.run_cli("add", "--label", "gpu-laptop (http://192.168.1.50:8010)",
                         "--allow-from", "192.168.1.50", stdin=TOKEN + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        self.assertNotIn(pt.hash_token(TOKEN), r.stdout + r.stderr)
        data, _ = pt.load(self.path)
        self.assertEqual(data["apps"][0]["allow_from"], ["192.168.1.50"])

    def test_add_without_a_token_on_stdin_fails(self):
        r = self.run_cli("add", "--label", "x", stdin="")
        self.assertEqual(r.returncode, 1)
        self.assertIn("16 characters", r.stderr)
        self.assertFalse(os.path.exists(self.path))

    def test_list_revoke_path(self):
        self.run_cli("add", "--label", "one", stdin=TOKEN + "\n")
        lst = self.run_cli("list")
        self.assertIn("1 paired app", lst.stdout)
        self.assertIn("open", lst.stdout)
        self.assertNotIn(pt.hash_token(TOKEN), lst.stdout)
        self.assertEqual(self.run_cli("path").stdout.strip(), self.path)
        self.assertEqual(self.run_cli("revoke", "nope").returncode, 1)
        self.assertEqual(self.run_cli("revoke", "one").returncode, 0)
        self.assertIn("closed", self.run_cli("list").stdout)


if __name__ == "__main__":
    unittest.main()
