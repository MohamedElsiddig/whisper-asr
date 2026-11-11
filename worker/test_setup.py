"""worker/setup.sh (make setup-worker / uninstall-worker / up check) in a scratch HOME and run dir.
Nothing is installed: setup runs with DRY_RUN=1, and `check` uses a fake env whose python is a shell script."""
import json
import os
import platform
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup.sh")


class SetupScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="setup-test-")
        self.home, self.run_dir = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "run")
        os.makedirs(self.home)
        os.makedirs(self.run_dir)
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)

    def sh(self, cmd, **env):
        e = {"PATH": os.environ["PATH"], "HOME": self.home, "RUN_DIR": self.run_dir,
             "WORKER_ENV_DIR": os.path.join(self.run_dir, "worker-env"),
             "SETUP_UNAME_S": "Darwin", "SETUP_UNAME_M": "arm64", **env}
        p = subprocess.run(["sh", SCRIPT, cmd], env=e, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def status(self):
        with open(os.path.join(self.run_dir, "worker-setup.json")) as f:
            return json.load(f)

    def fake_env(self, root, ok=True):
        os.makedirs(os.path.join(root, "bin"))
        py = os.path.join(root, "bin", "python")
        with open(py, "w") as f:
            f.write("#!/bin/sh\nexit %d\n" % (0 if ok else 1))
        os.chmod(py, 0o755)

    def test_setup_parakeet_dry_run_is_a_hash_pinned_repair_into_the_overlay_only(self):
        """P11 S1b: remove the old overlay, then `pip --target <env>/parakeet` binary-only, hash-checked, no deps."""
        env = os.path.join(self.run_dir, "worker-env")
        self.fake_env(env)
        os.makedirs(os.path.join(env, "parakeet"))                          # an old overlay to repair
        code, out = self.sh("setup-parakeet", DRY_RUN="1")
        self.assertEqual(code, 0, out)
        lines = [line for line in out.splitlines() if line.startswith("+ ")]
        self.assertEqual(lines[0], f"+ rm -rf {env}/parakeet")              # only the overlay, and first
        req = os.path.join(os.path.dirname(SCRIPT), "parakeet-requirements.txt")
        self.assertEqual(lines[1], f"+ {env}/bin/python -m pip install --disable-pip-version-check --no-deps "
                                   f"--only-binary=:all: --upgrade --require-hashes --target {env}/parakeet -r {req}")
        self.assertTrue(os.path.isdir(os.path.join(env, "parakeet")))       # dry run: nothing removed
        self.assertEqual(len(lines), 2)

    def test_the_parakeet_requirements_are_exact_pins_with_hashes_and_no_worker_env_packages(self):
        with open(os.path.join(os.path.dirname(SCRIPT), "parakeet-requirements.txt")) as f:
            text = f.read().replace("\\\n", " ")
        reqs = [line.split() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        self.assertIn("parakeet-mlx==0.5.3", [r[0] for r in reqs])
        for r in reqs:
            self.assertRegex(r[0], r"^[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*$")
            self.assertTrue(r[1:] and all(h.startswith("--hash=sha256:") and len(h) == 14 + 64 for h in r[1:]), r[0])
        names = {r[0].split("==")[0].lower() for r in reqs}
        for forbidden in ("numpy", "scipy", "mlx", "mlx-lm", "huggingface-hub", "huggingface_hub", "mlx-whisper"):
            self.assertNotIn(forbidden, names)

    def test_setup_parakeet_honours_parakeet_env_dir(self):
        env = os.path.join(self.run_dir, "worker-env")
        self.fake_env(env)
        code, out = self.sh("setup-parakeet", DRY_RUN="1", PARAKEET_ENV_DIR=os.path.join(self.run_dir, "elsewhere"))
        self.assertIn(f"--target {self.run_dir}/elsewhere ", out)

    def test_setup_parakeet_refuses_without_a_usable_worker_env(self):
        code, out = self.sh("setup-parakeet")
        self.assertEqual(code, 1)
        self.assertIn("make setup-worker first", out)

    def test_setup_parakeet_refuses_off_apple_silicon(self):
        code, out = self.sh("setup-parakeet", DRY_RUN="1", SETUP_UNAME_S="Linux", SETUP_UNAME_M="x86_64")
        self.assertEqual(code, 1)
        self.assertIn("Apple Silicon", out)

    def test_uninstall_parakeet_removes_only_the_overlay(self):
        env = os.path.join(self.run_dir, "worker-env")
        self.fake_env(env)
        overlay = os.path.join(env, "parakeet")
        os.makedirs(os.path.join(overlay, "parakeet_mlx"))
        code, out = self.sh("uninstall-parakeet")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(overlay))
        self.assertTrue(os.path.exists(os.path.join(env, "bin", "python")))   # the worker env stays
        code, out = self.sh("uninstall-parakeet")
        self.assertIn("nothing to remove", out)

    def test_fresh_mac_dry_run_creates_app_venv_and_installs_there_only(self):
        code, out = self.sh("setup", DRY_RUN="1")
        app_env = os.path.join(self.run_dir, "worker-env")
        if "Python 3.10+ is needed" in out:                  # no new-enough Python on this machine
            self.assertEqual(code, 1)
            return
        self.assertEqual(code, 0, out)
        self.assertIn(f"-m venv {app_env}", out)
        self.assertIn(f"+ {app_env}/bin/python -m pip install --disable-pip-version-check mlx-whisper huggingface_hub",
                      out)
        self.assertFalse(os.path.exists(app_env))            # dry run: nothing created
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "worker-setup.json")))

    def test_not_apple_silicon(self):
        code, out = self.sh("setup", DRY_RUN="1", SETUP_UNAME_M="x86_64")
        self.assertEqual(code, 1)
        self.assertIn("Apple Silicon", out)

    def test_check_missing_then_ready_and_status_file(self):
        code, out = self.sh("check")
        self.assertEqual(code, 1)
        self.assertIn("make setup-worker", out)
        self.assertEqual(self.status()["status"], "missing")
        self.fake_env(os.path.join(self.home, "whisper-env"))   # an existing ~/whisper-env is reused
        code, out = self.sh("check")
        self.assertEqual(code, 0, out)
        st = self.status()
        self.assertEqual((st["status"], st["env"]), ("ready", os.path.join(self.home, "whisper-env")))
        self.assertEqual(self.sh("python")[1].strip(), os.path.join(self.home, "whisper-env", "bin", "python"))

    def test_broken_env_is_missing(self):
        self.fake_env(os.path.join(self.run_dir, "worker-env"), ok=False)
        self.assertEqual(self.sh("check")[0], 1)
        self.assertEqual(self.status()["status"], "missing")

    def test_uninstall_removes_app_env_but_never_whisper_env(self):
        app_env = os.path.join(self.run_dir, "worker-env")
        self.fake_env(app_env)
        code, out = self.sh("uninstall")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(app_env))
        self.assertEqual(self.status()["status"], "missing")
        mine = os.path.join(self.home, "whisper-env")
        self.fake_env(mine)
        code, out = self.sh("uninstall")
        self.assertIn("kept", out)
        self.assertTrue(os.path.exists(mine))


if __name__ == "__main__":
    unittest.main()


class SetupModeTests(unittest.TestCase):
    """Decision 27: `make up` asks App + local GPU worker / App only, remembered in .env as SETUP_MODE."""
    sh, status, fake_env = SetupScriptTests.sh, SetupScriptTests.status, SetupScriptTests.fake_env

    def setUp(self):
        SetupScriptTests.setUp(self)
        self.envf = os.path.join(self.tmp, ".env")
        with open(self.envf, "w") as f:
            f.write("WORKER_TOKEN=abc\n")
        os.chmod(self.envf, 0o600)

    def up(self, answers=None, **env):
        e = {"PATH": os.environ["PATH"], "HOME": self.home, "RUN_DIR": self.run_dir, "ENV_FILE": self.envf,
             "WORKER_ENV_DIR": os.path.join(self.run_dir, "worker-env"),
             "SETUP_UNAME_S": "Darwin", "SETUP_UNAME_M": "arm64",
             "SETUP_INTERACTIVE": "1" if answers is not None else "0", **env}
        p = subprocess.run(["sh", SCRIPT, "up"], env=e, input=answers or "", capture_output=True, text=True,
                           timeout=60)
        return p.returncode, p.stdout.strip(), p.stderr

    def mode(self):
        with open(self.envf) as f:
            return [ln.strip() for ln in f if ln.startswith("SETUP_MODE=")]

    def test_non_interactive_missing_env_prints_steps_and_remembers_nothing(self):
        code, out, err = self.up()
        self.assertEqual((code, out), (0, "none"))
        self.assertIn("make setup-worker", err)
        self.assertIn("make up MODE=app-only", err)
        self.assertEqual(self.mode(), [])
        self.assertEqual(self.status()["status"], "missing")

    def test_choice_2_is_app_only_and_remembered(self):
        code, out, err = self.up("2\n")
        self.assertEqual((code, out), (0, "app-only"))
        self.assertIn("[2] App only", err)
        self.assertEqual(self.mode(), ["SETUP_MODE=app-only"])
        self.assertEqual(self.status()["status"], "app-only")
        self.assertEqual(oct(os.stat(self.envf).st_mode & 0o777), "0o600")       # .env keeps its permissions
        with open(self.envf) as f:
            self.assertIn("WORKER_TOKEN=abc", f.read())
        code, out, err = self.up()                                               # remembered: no question
        self.assertEqual(out, "app-only")
        self.assertNotIn("Choose 1 or 2", err)

    def test_mode_flag_non_interactive_and_bad_value(self):
        self.assertEqual(self.up(MODE="app-only")[1], "app-only")
        self.assertEqual(self.mode(), ["SETUP_MODE=app-only"])
        self.assertEqual(self.up(MODE="cpu")[0], 2)

    def test_linux_is_app_only_without_prompt(self):
        """Linux cannot run the MLX worker: up never prompts, remembers app-only and prints app-only."""
        code, out, err = self.up("", SETUP_INTERACTIVE="1", SETUP_UNAME_S="Linux", SETUP_UNAME_M="x86_64")
        self.assertEqual((code, out), (0, "app-only"))
        self.assertEqual(self.mode(), ["SETUP_MODE=app-only"])
        self.assertEqual(self.status()["status"], "app-only")
        self.assertNotIn("Choose 1 or 2", err)
        self.assertNotIn("[1] App + local GPU worker", err)
        self.assertIn("CUDA worker", err)
        self.assertIn("docker compose -f worker/cuda/docker-compose.yaml up -d", err)

    def test_choice_1_offers_setup_worker(self):
        code, out, err = self.up("1\nn\n")                      # declines the install: steps, mode full
        self.assertEqual((code, out), (0, "none"))
        self.assertIn("Run make setup-worker now", err)
        self.assertEqual(self.mode(), ["SETUP_MODE=full"])
        code, out, err = self.up("\n", DRY_RUN="1")                # remembered full: only the Y/n, then setup
        self.assertNotIn("Choose 1 or 2", err)
        if "Python 3.10+ is needed" not in err:
            self.assertEqual(out, "start")
            self.assertIn("pip install", err)

    def test_usable_env_starts_and_setup_switches_to_full(self):
        self.up(MODE="app-only")
        self.fake_env(os.path.join(self.home, "whisper-env"))
        self.assertEqual(self.up()[1], "app-only")                # app-only stays until switched
        code, out = self.sh("setup", ENV_FILE=self.envf)          # make setup-worker: env usable -> full
        self.assertEqual(code, 0)
        self.assertEqual(self.mode(), ["SETUP_MODE=full"])
        self.assertEqual(self.up()[1], "start")

    def test_makefile_up_app_only_starts_no_worker(self):
        """`make up MODE=app-only` in a copy of the repo (scratch HOME; the app start is stubbed)."""
        import shutil
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "worker"))
        os.makedirs(os.path.join(repo, "scripts"))
        for f in ("Makefile", ".env.example", "docker-compose.yml", "worker/setup.sh", "worker/supervisor.sh",
                  "worker/host-helper.sh", "scripts/install-helper-service.sh"):
            shutil.copy(os.path.join(root, f), os.path.join(repo, f))
        # `make up` runs scripts/install-helper-service.sh. Stubs first on PATH keep it off the owner's session
        # managers: `systemctl` says "no user systemd" (Linux: XDG autostart + an ad-hoc helper) and `launchctl`
        # plays launchd (macOS: `bootstrap` starts the plist's launcher, which runs `host-helper.sh run`, like
        # RunAtLoad would).
        stubs = os.path.join(self.tmp, "stub-bin")
        os.makedirs(stubs)
        with open(os.path.join(stubs, "systemctl"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        # G2-S0b: the plist runs the launcher app (ProgramArguments: <launcher> <repo>); `bootstrap` runs those two,
        # and a stub launcher build (HELPER_LAUNCHER_BUILD) makes a launcher that just execs the helper's `run`.
        with open(os.path.join(stubs, "launchctl"), "w") as f:
            f.write(r"""#!/bin/sh
echo "$*" >> "$HOME/launchctl.calls"
case "$1" in
  print) [ -f "$HOME/launchd.loaded" ] ;;
  bootout) rm -f "$HOME/launchd.loaded" ;;
  bootstrap) touch "$HOME/launchd.loaded"
    awk '/<key>ProgramArguments<\/key>/ {a=1; next} a && /<string>/ && n < 2 {
      sub(/.*<string>/, ""); sub(/<\/string>.*/, ""); print; n++ }' "$3" > "$HOME/launchd.args"
    { read -r exe; read -r repo; } < "$HOME/launchd.args"
    nohup "$exe" "$repo" >/dev/null 2>&1 </dev/null & ;;
esac
""")
        with open(os.path.join(stubs, "launcher-build.sh"), "w") as f:
            f.write(r"""#!/bin/sh
[ "$1" = --print-hash ] && { echo stub-1; exit 0; }
A="$2/Whisper ASR Helper.app"; mkdir -p "$A/Contents/MacOS" "$A/Contents/Resources"
printf '#!/bin/sh\ncd "$1" && exec /bin/sh "$1/worker/host-helper.sh" run\n' > "$A/Contents/MacOS/WhisperASRHelper"
chmod +x "$A/Contents/MacOS/WhisperASRHelper"; echo stub-1 > "$A/Contents/Resources/source-hash"
cat > "$A/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.whisper-asr.helper-launcher</string>
<key>CFBundleExecutable</key><string>WhisperASRHelper</string><key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
PL
if command -v codesign >/dev/null 2>&1; then codesign -s - --force "$A" 2>/dev/null; fi
exit 0
""")
        for n in ("systemctl", "launchctl", "launcher-build.sh"):
            os.chmod(os.path.join(stubs, n), 0o755)
        e = {"PATH": stubs + os.pathsep + os.environ["PATH"], "HOME": self.home,
             "HELPER_LAUNCHER_BUILD": os.path.join(stubs, "launcher-build.sh")}
        # make up starts the host helper in both modes (decision 29); stop it (never `make down`: that would run
        # docker compose down on the real project). Registered first, so it also runs when make fails half-way.
        self.addCleanup(subprocess.run, ["sh", os.path.join(repo, "worker", "host-helper.sh"), "stop"], env=e,
                        capture_output=True, timeout=30)
        p = subprocess.run(["make", "--no-print-directory", "up", "MODE=app-only", "UP_APP=true", "UP_TTS=true",
                            "TRIES=",
                            "URL=http://127.0.0.1:9"], cwd=repo, env=e, capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        out = p.stdout + p.stderr
        # (no exit-code check: the closing `make status` runs `docker compose ps`, which a scratch HOME lacks)
        if platform.system() == "Darwin":
            self.assertIn("enabled as a LaunchAgent", out)
            self.assertTrue(os.path.isfile(os.path.join(self.home, "Library", "LaunchAgents",
                                                        "local.whisper-asr.helper.plist")))
            self.assertTrue(os.access(os.path.join(self.home, "Applications", "Whisper ASR Helper.app", "Contents",
                                                   "MacOS", "WhisperASRHelper"), os.X_OK))
        else:
            self.assertIn("wrote the XDG autostart entry", out)
        self.assertTrue(os.path.isfile(os.path.join(repo, "run", "helper.pid")))
        self.assertIn("helper: running", out)
        self.assertIn("App-only mode", out)
        self.assertIn("worker: stopped", out)
        self.assertFalse(os.path.exists(os.path.join(repo, "run", "worker.pid")))
        with open(os.path.join(repo, ".env")) as f:
            self.assertIn("SETUP_MODE=app-only", f.read())
        with open(os.path.join(repo, "run", "worker-setup.json")) as f:
            self.assertEqual(json.load(f)["status"], "app-only")


class HelperStepTests(unittest.TestCase):
    """The setup.sh subcommands the host helper runs (decision 29), in a scratch HOME / run dir / .env."""
    sh, status, fake_env = SetupScriptTests.sh, SetupScriptTests.status, SetupScriptTests.fake_env

    def setUp(self):
        SetupScriptTests.setUp(self)
        self.envf = os.path.join(self.tmp, ".env")
        with open(self.envf, "w") as f:
            f.write("WORKER_TOKEN=abc\nSETUP_MODE=app-only\n")
        self.app_env = os.path.join(self.run_dir, "worker-env")

    def run_sh(self, *args, **env):
        e = {"PATH": os.environ["PATH"], "HOME": self.home, "RUN_DIR": self.run_dir, "ENV_FILE": self.envf,
             "WORKER_ENV_DIR": self.app_env, "SETUP_UNAME_S": "Darwin", "SETUP_UNAME_M": "arm64", **env}
        p = subprocess.run(["sh", SCRIPT, *args], env=e, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def info(self, **env):
        return dict(ln.split("=", 1) for ln in self.run_sh("info", **env)[1].splitlines() if "=" in ln)

    def test_info_reports_envs_and_mode(self):
        i = self.info()
        self.assertEqual((i["app_env_exists"], i["existing_found"], i["mode"]), ("0", "0", "app-only"))
        self.fake_env(os.path.join(self.home, "whisper-env"))
        i = self.info()
        self.assertEqual((i["existing_found"], i["existing_ok"], i["env"]),
                         ("1", "1", os.path.join(self.home, "whisper-env")))
        self.fake_env(self.app_env)                       # .worker-env made by setup wins over ~/whisper-env
        self.assertEqual(self.info()["env"], self.app_env)

    def test_reuse_existing_env(self):
        self.assertEqual(self.run_sh("check-python", REUSE_ENV="1")[0], 1)   # no ~/whisper-env yet
        self.fake_env(os.path.join(self.home, "whisper-env"))
        code, out = self.run_sh("check-python", REUSE_ENV="1")
        self.assertEqual(code, 0, out)
        code, out = self.run_sh("use-existing")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status()["status"], "ready")
        with open(self.envf) as f:
            self.assertIn("SETUP_MODE=full", f.read())

    def test_create_env_and_install_dry_run_use_the_app_env_only(self):
        self.fake_env(os.path.join(self.home, "whisper-env"))
        code, out = self.run_sh("install", REUSE_ENV="0", DRY_RUN="1")
        self.assertEqual(code, 0, out)
        self.assertIn(f"+ {self.app_env}/bin/python -m pip install", out)
        self.assertNotIn("whisper-env/bin/python -m pip", out)

    def test_mode_set_and_bad_value(self):
        self.assertEqual(self.run_sh("mode-set", "full")[0], 0)
        with open(self.envf) as f:
            self.assertEqual([ln for ln in f if ln.startswith("SETUP_MODE")], ["SETUP_MODE=full\n"])
        self.assertEqual(self.run_sh("mode-set", "cpu")[0], 2)

    def test_worker_start_and_stop_in_a_scratch_run_dir(self):
        """worker-start runs supervisor.sh with the env's python (a fake that sleeps) and waits for /health
        (a fake curl); worker-stop stops it. Only the scratch pidfile is used."""
        envdir = os.path.join(self.tmp, "env")
        os.makedirs(os.path.join(envdir, "bin"))
        with open(os.path.join(envdir, "bin", "python"), "w") as f:
            f.write("#!/bin/sh\nexec sleep 30\n")
        os.chmod(os.path.join(envdir, "bin", "python"), 0o755)
        fake_bin = os.path.join(self.tmp, "bin")
        os.makedirs(fake_bin)
        with open(os.path.join(fake_bin, "curl"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(fake_bin, "curl"), 0o755)
        env = {"WORKER_ENV_DIR": envdir, "PATH": fake_bin + ":" + os.environ["PATH"], "WORKER_PORT": "19999",
               "WORKER_START_TRIES": "5"}
        code, out = self.run_sh("worker-start", **env)
        pidfile = os.path.join(self.run_dir, "worker.pid")
        self.addCleanup(self.run_sh, "worker-stop", **env)
        self.assertEqual(code, 0, out)
        self.assertIn("worker started", out)
        with open(pidfile) as f:
            pid = int(f.read())
        os.kill(pid, 0)
        self.assertIn("already running", self.run_sh("worker-start", **env)[1])
        code, out = self.run_sh("worker-stop", **env)
        self.assertIn("worker stopped", out)
        self.assertFalse(os.path.exists(pidfile))
        import time
        for _ in range(20):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.25)
        else:
            self.fail("supervisor still running")


class GpuStartTests(unittest.TestCase):
    """P7: `setup.sh gpu-start` is a one-click setup. A fake `docker` on PATH records every call, so the decision
    logic (build the base image / build the app image / start) runs without a real Docker or container."""
    sh = SetupScriptTests.sh

    DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_CALLS"
if [ -n "${FAKE_DOCKER_ENV:-}" ]; then
  echo "$* :: WORKER_TOKEN=${WORKER_TOKEN:-<unset>} WHISPER_BIND=${WHISPER_BIND:-<unset>} WORKER_HOST_BIND=${WORKER_HOST_BIND:-<unset>}" >> "$FAKE_DOCKER_ENV"
fi
if [ -n "${FAKE_DOCKER_FAIL:-}" ] && echo "$*" | grep -q "$FAKE_DOCKER_FAIL"; then
  echo "fake docker: $* failed"; exit 1
fi
tag=$(echo "$FAKE_DOCKER_IMAGES/$3" | tr ':' '_')
case "$*" in
  "compose version") echo "Docker Compose version v2.40.3" ;;
  "image inspect "*) [ -f "$tag" ] || exit 1 ;;
  "compose -f "*" up -d") echo " Container whisper-asr-api  Started" ;;
  "compose -f "*" ps") echo "whisper-asr-api  whisper-asr-api:local  Up 2 seconds  0.0.0.0:9000->9000/tcp" ;;
esac
exit 0
"""

    def setUp(self):
        SetupScriptTests.setUp(self)
        self.bin = os.path.join(self.tmp, "bin")
        self.images = os.path.join(self.tmp, "images")
        self.calls = os.path.join(self.tmp, "docker.calls")
        self.envs = os.path.join(self.tmp, "docker.env")
        os.makedirs(self.bin)
        os.makedirs(self.images)
        docker = os.path.join(self.bin, "docker")
        with open(docker, "w") as f:
            f.write(self.DOCKER)
        os.chmod(docker, 0o755)
        ctx = os.path.join(os.path.dirname(os.path.dirname(SCRIPT)), "worker", "cuda")
        self.ctx, self.compose = ctx, os.path.join(ctx, "docker-compose.yaml")

    def gpu_start(self, *present, cmd="gpu-start", **env):
        for tag in present:
            open(os.path.join(self.images, tag.replace(":", "_")), "w").close()
        e = {"HOME": self.home, "RUN_DIR": self.run_dir, "SETUP_UNAME_S": "Linux", "SETUP_UNAME_M": "x86_64",
             "PATH": self.bin + ":" + os.environ["PATH"], "FAKE_DOCKER_CALLS": self.calls,
             "FAKE_DOCKER_ENV": self.envs, "FAKE_DOCKER_IMAGES": self.images, **env}
        p = subprocess.run(["sh", SCRIPT, cmd], env=e, capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def docker_calls(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as f:
            return [ln.strip() for ln in f if ln.strip()]

    def docker_env(self, call):
        """The WORKER_* / WHISPER_BIND values the fake docker saw on the `call` whose text contains `call`."""
        if not os.path.exists(self.envs):
            return None
        with open(self.envs) as f:
            for line in f:
                text, _, values = line.partition(" :: ")
                if call in text:
                    return dict(part.split("=", 1) for part in values.split())
        return None

    def test_no_images_builds_base_then_app_then_starts(self):
        code, out = self.gpu_start()
        self.assertEqual(code, 0, out)
        self.assertIn("building the CUDA base image (one time)", out)
        self.assertIn("building the CUDA worker app image", out)
        self.assertEqual(self.docker_calls(), [
            "compose version",
            "image inspect whisper-asr:cuda",
            f"build -t whisper-asr:cuda -f {self.ctx}/Dockerfile.base {self.ctx}",
            "image inspect whisper-asr-api:local",
            f"compose -f {self.compose} build whisper-asr-api",
            f"compose -f {self.compose} up -d",
            f"compose -f {self.compose} ps",
        ])

    def test_existing_images_start_without_any_build(self):
        code, out = self.gpu_start("whisper-asr:cuda", "whisper-asr-api:local")
        self.assertEqual(code, 0, out)
        self.assertIn("CUDA base image present", out)
        self.assertIn("skipping the build", out)
        self.assertEqual(self.docker_calls(), [
            "compose version",
            "image inspect whisper-asr:cuda",
            "image inspect whisper-asr-api:local",
            f"compose -f {self.compose} up -d",
            f"compose -f {self.compose} ps",
        ])

    def test_base_present_but_app_missing_builds_only_the_app(self):
        code, out = self.gpu_start("whisper-asr:cuda")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.docker_calls(), [
            "compose version",
            "image inspect whisper-asr:cuda",
            "image inspect whisper-asr-api:local",
            f"compose -f {self.compose} build whisper-asr-api",
            f"compose -f {self.compose} up -d",
            f"compose -f {self.compose} ps",
        ])

    def test_failed_base_build_ends_with_one_error_line_and_starts_nothing(self):
        code, out = self.gpu_start(FAKE_DOCKER_FAIL="build -t whisper-asr:cuda")
        self.assertEqual(code, 1, out)
        self.assertEqual([ln for ln in out.splitlines() if "ERROR" in ln],
                         [f"ERROR could not build the CUDA base image whisper-asr:cuda (see the build output above)"])
        self.assertEqual(self.docker_calls(),
                         ["compose version", "image inspect whisper-asr:cuda",
                          f"build -t whisper-asr:cuda -f {self.ctx}/Dockerfile.base {self.ctx}"])   # never `up`

    def test_dry_run_prints_the_commands_and_runs_nothing(self):
        code, out = self.gpu_start(DRY_RUN="1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.docker_calls(), [])                                            # docker never called
        for want in ("docker image inspect whisper-asr:cuda", "docker build -t whisper-asr:cuda",
                     "build whisper-asr-api", f"docker compose -f {self.compose} up -d",
                     f"docker compose -f {self.compose} ps"):
            self.assertIn(want, out)

    # ---------------------------------------------------------------- A76: gpu-stop / gpu-restart
    def test_gpu_stop_is_compose_stop_of_the_cuda_project_only(self):
        code, out = self.gpu_start(cmd="gpu-stop")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.docker_calls(), ["compose version", f"compose -f {self.compose} stop"])
        self.assertIn("CUDA worker stopped", out)

    def test_gpu_stop_failure_is_reported(self):
        code, out = self.gpu_start(cmd="gpu-stop", FAKE_DOCKER_FAIL="stop")
        self.assertEqual(code, 1)
        self.assertIn("ERROR docker compose stop failed", out)

    def test_gpu_restart_stops_then_recreates_and_never_goes_down(self):
        code, out = self.gpu_start("whisper-asr:cuda", "whisper-asr-api:local", cmd="gpu-restart")
        self.assertEqual(code, 0, out)
        calls = self.docker_calls()
        stop, up = f"compose -f {self.compose} stop", f"compose -f {self.compose} up -d --force-recreate"
        self.assertLess(calls.index(stop), calls.index(up))
        self.assertFalse([c for c in calls if " down" in c or " rm" in c or "-v" in c.split()], calls)

    def test_gpu_restart_does_not_start_when_the_stop_failed(self):
        code, out = self.gpu_start("whisper-asr:cuda", "whisper-asr-api:local", cmd="gpu-restart", FAKE_DOCKER_FAIL=" stop")
        self.assertEqual(code, 1)
        self.assertFalse([c for c in self.docker_calls() if "up -d" in c])

    def test_gpu_restart_still_exports_the_env_file_values(self):
        envf = self.env_file(WORKER_TOKEN="t" * 32, WORKER_HOST_BIND="127.0.0.1")
        code, out = self.gpu_start("whisper-asr:cuda", "whisper-asr-api:local", cmd="gpu-restart", ENV_FILE=envf)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.docker_env("--force-recreate")["WORKER_TOKEN"], "t" * 32)

    def test_dry_run_of_stop_and_restart_prints_the_commands(self):
        code, out = self.gpu_start(cmd="gpu-stop", DRY_RUN="1")
        self.assertIn(f"+ docker compose -f {self.compose} stop", out)
        code, out = self.gpu_start(cmd="gpu-restart", DRY_RUN="1")
        self.assertIn(f"+ docker compose -f {self.compose} up -d --force-recreate", out)
        self.assertEqual(self.docker_calls(), [])

    # ---------------------------------------------------------------- #50 S0: the values compose needs
    def env_file(self, **values):
        path = os.path.join(self.tmp, "repo.env")
        with open(path, "w") as f:
            f.write("# the repo .env, read by setup.sh\n")
            for key, value in values.items():
                f.write(f"{key}={value}\n")
        return path

    def test_token_and_both_binds_from_the_env_file_reach_compose(self):
        """F1: WORKER_HOST_BIND was documented in .env.example but never exported, so gpu-start always published
        on 0.0.0.0 whatever the file said. Every value compose needs comes from ENV_FILE (worker/cuda has no .env)."""
        envf = self.env_file(WORKER_URL="http://host.docker.internal:9001", WORKER_TOKEN="t" * 32,
                             WHISPER_BIND="0.0.0.0", WORKER_HOST_BIND="127.0.0.1")
        code, out = self.gpu_start("whisper-asr:cuda", "whisper-asr-api:local", ENV_FILE=envf)
        self.assertEqual(code, 0, out)
        seen = self.docker_env("up -d")
        self.assertEqual(seen, {"WORKER_TOKEN": "t" * 32, "WHISPER_BIND": "0.0.0.0",
                                "WORKER_HOST_BIND": "127.0.0.1"})
        self.assertEqual(self.docker_env("compose version"), seen)          # exported once, before the first call

    def test_a_value_already_in_the_environment_wins_over_the_env_file(self):
        envf = self.env_file(WORKER_TOKEN="f" * 32, WORKER_HOST_BIND="127.0.0.1")
        code, out = self.gpu_start(ENV_FILE=envf, WORKER_TOKEN="e" * 32, WORKER_HOST_BIND="0.0.0.0")
        self.assertEqual(code, 0, out)
        seen = self.docker_env("up -d")
        self.assertEqual((seen["WORKER_TOKEN"], seen["WORKER_HOST_BIND"]), ("e" * 32, "0.0.0.0"))
        self.assertEqual(seen["WHISPER_BIND"], "<unset>")                  # not in the file: compose's default


@unittest.skipUnless(shutil.which("docker"), "docker CLI is not installed")
class ComposeHostBindTests(unittest.TestCase):
    """The other half of F1: `docker compose config` turns WORKER_HOST_BIND into the published `host_ip`.

    No container is created (`config` only resolves the file), and the real compose file is used, so the knob the
    docs promise is what the worker actually binds on the host. **Host-only:** it needs the `docker` CLI with the
    compose plugin (`python3 -m unittest worker.test_setup` on the dev box / the owner's laptop); it skips
    elsewhere, e.g. inside the app image.
    """
    compose = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "worker", "cuda", "docker-compose.yaml")
    # Everything Compose itself reads from the caller's shell would decide the answer for us instead of the env
    # we pass below: a `COMPOSE_FILE`/`COMPOSE_PROFILES` set by another session can add services, and
    # `COMPOSE_PROJECT_NAME` would rename the project.
    CLEAR = ("WORKER_HOST_BIND", "WHISPER_BIND", "WORKER_TOKEN",
             "COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_PROJECT_NAME", "COMPOSE_ENV_FILES")

    @classmethod
    def setUpClass(cls):
        # The compose CLI plugin lives in the real ~/.docker/cli-plugins: under a scratch HOME (how this suite is
        # run on the Mac) `docker compose` does not exist, which is "cannot check here", not a failure.
        try:
            p = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise unittest.SkipTest(f"docker compose is not usable here: {exc}")
        if p.returncode != 0:
            raise unittest.SkipTest("docker compose is not available here (a scratch HOME has no "
                                    f"~/.docker/cli-plugins): {(p.stderr or p.stdout).strip()[:200]}")

    def config(self, **env):
        e = {k: v for k, v in os.environ.items() if k not in self.CLEAR}
        e.update(env)
        # cwd = worker/cuda, so no stray .env from the repo root can decide the answer for us
        p = subprocess.run(["docker", "compose", "-f", self.compose, "config"], env=e, cwd=os.path.dirname(self.compose),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def test_worker_host_bind_narrows_the_published_port(self):
        self.assertIn("host_ip: 127.0.0.1", self.config(WORKER_HOST_BIND="127.0.0.1"))
        self.assertIn("host_ip: 0.0.0.0", self.config(WORKER_HOST_BIND="0.0.0.0"))
        self.assertIn("host_ip: 0.0.0.0", self.config())                     # unset: the old behaviour


@unittest.skipUnless(shutil.which("docker"), "docker CLI is not installed")
class ComposeTtsCompanionTests(unittest.TestCase):
    """Stage MT: the app's `tts-paradee` companion is optional. It sits in the `tts` profile and the app's
    `depends_on` says `required: false`, so `docker compose up -d app` (and the redeploy) never builds or waits for
    it — Compose builds a missing *required* or *profile-enabled* dependency and fails `up` when that build fails.
    `config` only; nothing is built or started. Host-only, like ComposeHostBindTests."""
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    CLEAR = ComposeHostBindTests.CLEAR
    setUpClass = ComposeHostBindTests.setUpClass

    def config(self, *profiles):
        if not os.path.isfile(os.path.join(self.repo, ".env")):
            self.skipTest("no .env (make init writes it); docker-compose.yml's env_file needs one")
        e = {k: v for k, v in os.environ.items() if k not in self.CLEAR}
        args = ["docker", "compose", "-f", os.path.join(self.repo, "docker-compose.yml")]
        for prof in profiles:
            args += ["--profile", prof]
        p = subprocess.run(args + ["config", "--format", "json"], env=e, cwd=self.repo, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout)["services"]

    def test_plain_up_leaves_the_companion_out(self):
        services = self.config()
        self.assertNotIn("tts-paradee", services)
        self.assertEqual(services["app"]["depends_on"]["tts-paradee"],
                         {"condition": "service_started", "required": False})

    def test_the_tts_profile_brings_it_in_with_its_limits(self):
        t = self.config("tts")["tts-paradee"]
        self.assertEqual(t["profiles"], ["tts"])
        self.assertNotIn("ports", t)
        self.assertEqual((int(t["mem_limit"]), float(t["cpus"]), int(t["pids_limit"])), (2560 * 1024 * 1024, 4.0, 256))

    def test_make_up_starts_it_after_the_app_and_never_fatally(self):
        with open(os.path.join(self.repo, "Makefile")) as f:
            mk = f.read()
        self.assertIn("UP_TTS ?= docker compose --profile tts up -d --build tts-paradee", mk)
        up = mk[mk.index("\nup: init"):]
        up = up[:up.index("\n\n")]
        self.assertLess(up.index("$(UP_APP)"), up.index("$(UP_TTS) ||"))      # the app first; a failure is a note
        self.assertIn("--profile tts down", mk)
