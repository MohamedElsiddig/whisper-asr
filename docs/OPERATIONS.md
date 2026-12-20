# Operations guide

> **Purpose:** How to set up, secure, connect and test a running Whisper ASR install. · **Audience:** operators, agents · **Status:** current

This guide covers everything after `make up`: machines and models, network access, keys, integrations, dictation and tests. Endpoints are specified in [API-CONTRACT.md](API-CONTRACT.md).

## Setup and models

### This machine

`make up` also starts the host helper (`worker/host-helper.sh`, plain `sh`; `make down` stops it). The helper accepts only a fixed list of actions from the local app, through `run/helper/requests/`.

Through it, **System → Machines & models → This machine** shows what was detected (OS, chip, memory, LM Studio and its models, worker state) and can:

- **Set up this Mac as a worker:** a Python environment in `.worker-env/` (about 2 minutes), or reuse an existing `~/whisper-env`.
- Start or stop the worker.
- **Remove worker from this machine:** deletes `.worker-env/` only; models, recordings and jobs stay.

### Another machine (remote worker)

The app can print one command that sets up a worker on a second machine and calls back with a one-time code. The script is `worker/agent/install.sh`, served at `GET /api/worker/install.sh`. The console has no card for this yet.

- It needs a checkout of this repository on that machine (`--repo`).
- It prints missing prerequisites instead of installing them, unless you pass `--allow-packages`.
- It writes the app-issued token to `worker/cuda/.env` (mode 600; an existing file is kept as `.env.bak`).
- It never adopts a worker that is already running; a non-default `--port` gets its own container and project.
- A machine that cannot build `whisper-asr-api:local` (it derives from the undistributed `whisper-asr:cuda`) takes `--image <published image>`. The image is written to `.env` as `WORKER_IMAGE`, pulled and started with `up -d --no-build`.
- The printed command does not add `--image` yet; add `--image mohamedelsiddig/whisper-asr-cuda-worker:latest` by hand.
- Traffic is plain HTTP on the LAN. Contract: [API-CONTRACT.md → Remote worker setup](API-CONTRACT.md#remote-worker-setup).

The app image uses the same hook: `APP_IMAGE=<published app image> docker compose pull app`. Neither image contains a `.env`, model weights, recordings or transcripts; `python3 scripts/check_build_context.py` verifies this.

**Published CUDA worker image:** `mohamedelsiddig/whisper-asr-cuda-worker:latest` (linux/amd64, about 6.1 GB uncompressed). Its built-in text model is compiled for **sm_89** (Ada, RTX 40-series). `worker/cuda/Dockerfile.api` takes `--build-arg CUDA_ARCHS=` (compose: `${CUDA_ARCHS:-89}`), and the remote agent builds for the card's compute capability. Whisper runs on any NVIDIA card; only the built-in clean-up model needs kernels for that GPU.

### Choosing a model

- **System → Machines & models → Workers & models** sets the default model for final transcripts and for Live (both Turbo by default; Live can also use Cohere on the CUDA worker).
- You can override the model per upload or recording, next to Language and Worker.
- **Unload** (header pill or the model's row) frees a resident model without touching its files. **Remove from disk** deletes the model files; recordings and transcripts are kept. The built-in clean-up model has the same two actions on its Text model card.
- **Compare** reruns a finished job with another model and shows the share of words that differ and the changed names. **Use Large-v3 transcript** (or Turbo) swaps the transcript and keeps the old one as a variant; the original is never deleted.

### No speech on your mic

For two-channel call recordings where your microphone picked up nothing real, the job reports "No speech detected on your mic" instead of showing invented lines. The hidden lines can still be shown.

### Generated documents folder (Linux)

Documents are copied to `~/Downloads/whisper-asr/`. On Linux this folder and its contents must be owned by you, never root.

- `make init` creates it as you and writes `APP_UID` / `APP_GID` (from `id -u` / `id -g`) to `.env`. The app container runs as that uid, and a one-shot `volume-init` step makes the data volumes writable for it.
- If the folder already holds root-owned files, repair it once with `make fix-output-owner` (`DIR=… YES=1` for another folder under your home).
- A document that could not be copied is flagged in the job's Documents panel; it still opens in the console.
- If you change `APP_UID` after the first run, rebuild with `make up`.
- Rootless Docker: set `APP_UID=0` and `APP_GID=0` in `.env`. With `userns-remap`, ask your Docker admin which container uid maps to you. `make fix-output-owner` cannot fix shifted ids. Neither setup is tested.

## Network access and security

The app binds to `127.0.0.1` by default. Provider keys are stored in the app's Docker volume and never shown again in full; `.env` is git-ignored.

To use the console from a phone or another computer, set `APP_BIND=0.0.0.0` in `.env` and run `make up`. **Set an access password first** (System → Storage & access, or `PUT /api/settings`); without one the console is open to the whole network. The phone's microphone also needs [HTTPS](#https-for-the-microphone).

| Setting | Effect |
|---|---|
| Access password | Required for the UI, static files, `/docs`, `/api` (including the event stream), `/mcp`, `/v1` and `/openai/v1`. Browsers show a Basic dialog: any username, the password as the password. |
| `Authorization: Bearer <password>` | How OpenAI-compatible clients send it (or `curl -u <password>: …`). `GET`/`HEAD /v1/models` stays public for healthchecks. |
| `APP_PASSWORD` | Seeds the password on first boot only; changes in Settings win afterwards. |
| `AUTH_TRUST_LOOPBACK=0` | Removes the exemption for requests from inside the container. Required with `network_mode: host`. |
| `make reset-password` | Clears the password if you are locked out. |

- Requests from inside the container (the Docker healthcheck, the stdio MCP proxy) are exempt.
- Host clients that use the published port, such as LM Studio or Claude Code on `http://localhost:9000/mcp`, arrive through the Docker gateway and must send the header.
- After 10 failed attempts from one address in 5 minutes, that address gets `429 Too Many Requests` for a while. All host clients share the gateway address, so a few wrong passwords there lock out every host client (not LAN clients) for a few minutes.
- The password protects the app only. The worker ports (MLX worker `127.0.0.1:9001`, CUDA worker `9000`) are not covered.
- Traffic is plain HTTP and the Basic header is base64, not encryption. Use a trusted LAN or HTTPS.

## HTTPS for the microphone

Browsers allow the microphone (and the call recorder) only in a secure context: `https://` or `localhost`. `http://<lan-ip>:8010` is not one. Start the optional HTTPS proxy, one nginx in front of the same app container:

```sh
make up-tls   # make up + a self-signed certificate + the proxy on :8443
make tls      # the same, when the app is already running
```

Open `https://<lan-ip>:8443` on the device (the command prints it, for example `https://192.168.1.50:8443`) and accept the certificate warning once.

- **One app.** The proxy forwards to `app:9000`: same container, database and jobs. Plain HTTP on `APP_HOST_PORT` keeps working. `APP_TLS_PORT` changes the HTTPS port.
- **Works with `APP_BIND=127.0.0.1`.** The proxy reaches the app over Docker's network, so only the HTTPS port is exposed.
- **Self-signed certificate:** `run/tls/server.crt` and `server.key` (git-ignored, 825 days, RSA 2048), covering `localhost`, the host name and its LAN addresses. `openssl` runs in Docker.

| Command | Effect |
|---|---|
| `FORCE=1 make tls` | Re-issue with the same private key (for example after the LAN address changed) |
| `ROTATE_KEY=1 make tls` | Issue with a new key |
| `TLS_HOSTS="10.0.0.5 nas.lan" make tls` | Add addresses or names |

`make tls` also writes `run/tls/public/` (the certificate and key fingerprint), the only part the app container sees.

**Security notes**

- The access password still applies: proxied requests come from the proxy container, not loopback. The failed-attempt limiter therefore sees one shared address.
- The app must keep ignoring `X-Forwarded-For`. Do not start it with `--proxy-headers` or `FORWARDED_ALLOW_IPS=*`, or a client could claim `127.0.0.1` and skip the password.
- LAN only. Publishing to the internet needs a real certificate for a real host name.

## API keys

Give each client its own key instead of sharing the password, so you can see what each one uses and revoke it alone. Manage keys in **System → Storage & access → API keys** or with `POST`/`PATCH`/`DELETE /api/keys`. A key (`wak_<id>_<secret>`) is shown once.

| Scope | Opens |
|---|---|
| `v1` | `/v1` and `/openai/v1`: transcription, translation, text-to-speech, dictation clean-up |
| `mcp` | `/mcp` |
| `lm_proxy` | The LM Studio proxy |
| `upload` | Only `POST /api/jobs`, for the [iPhone share shortcut](IPHONE-SHARE.md) |

```sh
curl http://localhost:9000/v1/audio/transcriptions -H "Authorization: Bearer wak_xxxxxxxx_..." -F file=@a.wav
claude mcp add --transport http whisper-asr http://localhost:9000/mcp --header "Authorization: Bearer wak_xxxxxxxx_..."
```

- By default `/v1` and `/mcp` are open. **Require a key** (`PUT /api/keys/require {"v1": true}`, likewise `"mcp"`) makes a request need a valid key of that scope or the access password. Loopback callers need no key.
- An existing `API_KEY` in `.env` is imported as "Legacy API_KEY", and `/v1` keeps requiring it until you switch the requirement off or revoke it. The LM Studio proxy's existing key is imported the same way.
- No key opens the console (`/api`); only the access password does.
- **Keys protect the API only when an access password is set.** Without one, anyone on the network can use `/api/keys` to create keys or turn the requirement off.

## Calendars

Set `MS_CLIENT_ID` (and `MS_TENANT`, default `common`) and `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` in `.env` to enable calendar sign-in from the desktop app. These are public-client ids; set an access password anyway.

An account is held either on the desktop (which syncs and pushes) or on the server (which syncs every 15 minutes with a read-only token). Registration steps: [plans/P12-DESKTOP-PLAN.md](plans/P12-DESKTOP-PLAN.md) section 5.2. ICS calendar links are added in **System → Connections → Calendars**.

## Home Assistant

The app can serve Home Assistant's Assist over Wyoming (speech-to-text and text-to-speech) and proxy LM Studio for its conversation agent. Manage everything in **System → Connections → Home Assistant** and **LM Studio proxy**, or through the API.

### Exposing the ports

Nothing listens until you add a listener. To let Home Assistant reach the app, either:

- use **Network access** in the Home Assistant card (`POST /api/wyoming/network`), or
- add these lines to `.env` and run `make up`:

```sh
COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml
WYOMING_BIND=<this machine's LAN address>
```

`POST /api/wyoming/network {"mode": "lan", "bind": "192.168.1.50"}` takes one of the addresses listed by `GET /api/wyoming/network` (Docker and VPN addresses are refused); `{"mode": "local"}` returns to `127.0.0.1`. The host helper writes the `.env` lines and restarts the app (about 10 s), keeps a backup in `.env.wyoming-backup` and rolls back if the app does not come back. It is refused while a job is transcribing (add `"wait": true` to apply afterwards) and never touches `APP_BIND`.

| Setting | Default | Meaning |
|---|---|---|
| `WYOMING_BIND` | `127.0.0.1` | Address the listeners and the proxy publish on |
| `WYOMING_PORTS` | `10310-10319` | Port range for listeners (at most 128 ports). Use `10200-10302` to keep the preset ports. |
| `LM_PROXY_PORT` | `10320` | LM Studio proxy port |

- Give every listener an allowlist with the Home Assistant host's address. Wyoming has no password. This machine's own clients on `127.0.0.1` are allowed.
- On macOS, Docker Desktop shows LAN callers as its gateway, so an allowlist cannot admit Home Assistant by address. Serve Home Assistant from a Linux host.
- Never set `APP_BIND` for Wyoming. `make dev` publishes the same range.

### Speech-to-text

Listeners are added with `POST /api/wyoming/listeners` and listed by `GET /api/wyoming`, one port each. Presets: `Speak EN` 10200, `Speak AR` 10201, `Assist EN` 10300, `Assist AR` 10302. With the default range they take the lowest free ports. A port already in use is refused (`port_in_use`).

Transcribed text is never logged; it is kept in History only for a listener with **Keep in History** on.

### Text-to-speech

`Speak EN` and `Speak AR` listeners speak Assist's answers:

| Language | Engine | Voices | Model download |
|---|---|---|---|
| English | Paradee (CPU) | four | `POST /api/tts/models/paradee-8m-v1.2/download` (8.46 MB) |
| Arabic | Supertonic 3 (CPU, same companion) | one female (`ar_female` → F1) | `POST /api/tts/models/supertonic-3/download` (401 MB) |

- Models download only on that request (never at startup, from a listener, a preset or a test). Each is pinned and checked against its sha256 into the `tts-models` volume.
- Speech runs in the optional `tts-paradee` container (compose profile `tts`, no published port). `make up` starts it after the app; `make tts-up` builds or restarts it alone. A plain `docker compose up -d app` leaves it out, and English speech then answers `offline`.
- Home Assistant lists every voice of a listener in its language; the one picked there wins.
- `POST /api/tts/sample` plays a fixed sentence. `POST /v1/audio/speech` speaks any text (up to 5000 characters) for OpenAI-style clients. Spoken text is never logged or stored.
- Older English LFM3 listeners are migrated to Paradee (voice `af_heart`), Arabic ones to Supertonic 3.
- An old companion image without Supertonic reports `not_supported`; update it with `make tts-up`.

| Setting | Default | Meaning |
|---|---|---|
| `TTS_FIRST_BYTE_SEC` | `75` | Wait for the first audio after a model was idle |
| `TTS_ENGINE_TIMEOUT_SEC` | `20` | Maximum gap between later audio |
| `TTS_MAX_CHARS` | `5000` | Text limit |
| `SUPERTONIC_THREADS` | `2` | ONNX threads for Arabic (1–8) |

The companion is capped at 2.5 GB RAM, 4 CPUs and 256 processes. Supertonic 3 uses voice F1, 8 steps and one synthesis at a time, resampled from 44.1 kHz to `audio/L16;rate=24000`; Arabic text is split into parts of at most 150 characters with digits spoken as words. Its 18 weight files (pinned `Supertone/supertonic-3@724fb5ab`) are never in the image.

The companion's Python dependencies install from the hash-checked `tts/paradee/requirements.lock`. To refresh it, build the `builder` stage, run `pip freeze --path /install/lib/python3.12/site-packages` inside it and hash the result from PyPI. See [API-CONTRACT.md → Text-to-speech](API-CONTRACT.md#text-to-speech).

### LM Studio proxy

Home Assistant's **Local LLMs** integration can reach LM Studio through the app on port `10320` instead of LM Studio's own 1234.

- Turn it on with `PATCH /api/lm-proxy {"enabled": true}`; this creates its API key, shown once. `POST /api/lm-proxy/key` rotates it.
- It reuses the LM Studio address and optional token from **System → Text & documents → Text model**, and follows the same allowlist rules as the listeners.
- In Home Assistant use `http://<this machine>:10320/v1` with the key. Backend: OpenAI Compatible "Conversations" (recommended), "Responses" or Anthropic "Messages".
- It serves any LM Studio or OpenAI client: chat, completions, responses, messages, `/api/v1/chat`, `/api/v0` chat and completions, embeddings, stored responses (read and stop, never delete) and every read under `/api/v0/` and `/api/v1/`.
- Load, unload and download pass only with **Manage models** on; a load first frees the worker's speech models on a shared GPU. Deletes and LM Studio settings are never passed.
- External MCP tools are removed unless allowed. The model can be pinned (**Always use**).
- It tells GPU sharing which model is answering, so that model is never unloaded mid-answer.
- Prompts, answers, keys and the token are never logged. See [API-CONTRACT.md → LM Studio conversation proxy](API-CONTRACT.md#lm-studio-conversation-proxy).

## GPU sharing

Before a clean-up, translation or dictation clean-up on LM Studio, the app checks whether the text model fits next to Whisper. The policy is **Off**, **Smart** (default) or **Always swap**, set on the Text model card.

- Smart frees only what it must: the app's Whisper model first, then LM Studio models this app loaded.
- It never unloads a model LM Studio is answering for this app, nor another client's model unless it is on the **may unload** list.
- `GET /api/gpu-share` shows the policy, free memory and recent decisions.

## MCP

```sh
claude mcp add --transport http whisper-asr http://localhost:9000/mcp
```

Tools: `transcribe`, `get_transcript`, `list_jobs`, `generate_documents`, `get_document_instructions`, `save_document`, `health`.

- With a password or required key, add `--header "Authorization: Bearer <key>"`. Host clients reach the container through the Docker gateway, so without the header they get `401`.
- Claude Desktop can use stdio inside the container: `docker exec -i whisper-asr-app-1 python -m whisper_app.mcp_stdio`. See [ARCHITECTURE.md](ARCHITECTURE.md#interfaces).

## Dictation

Desktop apps type what you say at the cursor using your own Whisper model. Full guides: [dictate/linux/README.md](../dictate/linux/README.md) and [dictate/mac/README.md](../dictate/mac/README.md).

### Linux

Supports KDE Plasma on X11 and Wayland (including XWayland). Press a shortcut, speak, press it again, or hold the round microphone bubble at the bottom of the screen. A take also ends after 2.5 s of quiet once you have spoken.

**Setup.** **System → Machines & models → Dictation → Enable dictation** checks and installs the system packages, then installs the app, its desktop entries, autostart and a config file. The card shows what is installed and lets you re-record both shortcuts, turn dictation off, or remove it (your settings are kept unless you tick **Also delete my settings**). Re-running it never overwrites a recorded shortcut.

**Requirements**, installed automatically when missing with the distribution's package manager (pacman, apt, dnf or zypper) through one `pkexec` prompt, or reported as a command to run:

| Required | Optional |
|---|---|
| `pw-record` (PipeWire) | `notify-send` |
| GTK 3 + PyGObject | a second typing tool |
| `AyatanaAppIndicator3` or `AppIndicator3` | `kbuildsycoca6` (KDE menu cache) |
| `wtype` or `xdotool` | |

A missing optional piece never stops the install. The app lives in `~/.local`; the only host service is the host helper.

**Shortcuts**

| Shortcut | Action |
|---|---|
| `Meta+Alt+D` | Dictate in the spoken language (auto-detect by default; force Arabic or English in **Settings → Language**) |
| `Meta+Alt+T` | Translate into **Settings → Translate target** (English by default) |

- Translation to English uses Whisper. Any other target language needs a text model (**System → Text & documents → Text model**: LM Studio, Ollama, built-in or cloud); it is local unless you pick Cloud in **Translate with**. The time limit is 30 s plus a little per character, at most 90 s.
- If the text model is off or fails, the take is an error and nothing is typed; the transcript is kept for **Retry**. Set **Translate with → Whisper Large-v3** (download it in **System → Models**) to use Whisper instead.
- Shortcut changes apply at once: the helper rebinds the chord through KGlobalAccel. Without a KDE daemon, or when KDE refuses the chord, the log says `shortcuts: live rebind skipped (<reason>)` and the chord applies at next sign-in.
- A chord is modifiers plus a key (`Meta+Alt+D`), or a single safe key: `F1`–`F24`, `Print`, `Pause`, `ScrollLock`.

**On screen.** At rest the app is a 56×56 mic bubble; during a take it expands into a 300×56 pill (level, timer, **Stop**) and collapses 5 s after `Done · typed`. The tray icon has **Start/Stop**, **Translate**, **Copy last transcript**, **Settings…** and **Quit**. The shortcut keeps focus in your text field better than the tray.

- **Settings → Dictation → Stop after silence** changes or disables the 2.5 s auto-stop (`0` = never). It never stops a take that has heard nothing.
- **Settings → Pill → Mic bubble** hides the bubble.

**Typing and pasting.** The app pastes through KDE's Remote Desktop portal: the transcript goes on the clipboard and the portal presses **Ctrl+V** (or **Shift+Insert**) at the cursor. Consent is asked once; **Settings → Paste at the cursor** shows `Ready`, `Not allowed yet`, `Not available` or `Off`, with **Allow now** / **Revoke**. Without the portal the app tries `wtype`, then `xdotool` (XWayland windows), then the clipboard with a "press Ctrl+V" toast. `ydotool` is an optional fallback. Check the portal with `whisper-dictate --portal-test [--restore]`.

**Desktop entries.** The installer adds the visible **Whisper Dictate** entry and two hidden entries carrying the chords: `whisper-dictate --toggle` and `whisper-dictate --translate`. KDE reads `X-KDE-Shortcuts` from them; the helper runs `kbuildsycoca6` after a change.

**Files**

| Path | Contents |
|---|---|
| `dictate/linux/whisper-dictate` | The GTK 3 app (`--self-test`) |
| `dictate.sh` | Headless fallback for SSH or no display |
| `~/.config/whisper-asr/dictate.conf` | Config (mode 0600) |
| `~/.local/state/whisper-asr/dictate.log` | Log (never the transcript or the password) |

### macOS

`make dictate` builds and signs **Whisper Dictate.app** (menu bar; `⌃⌥D` dictate, `⌃⌥T` translate; same `dictate.conf` format as Linux) with the Command Line Tools' `swiftc`. `make dictate-install` copies it to `~/Applications`, verified before it replaces anything. Open it with `open -b local.whisper-asr.dictate`. Requires macOS 27 on Apple silicon.

**Open Console…** in its menu opens a native window: History (search, filters, CSV, retry and delete, live updates), the transcript page (player, Copy, Download `.txt`/`.srt`/`.vtt`/`.json` to `~/Downloads`) and offline copies (History and the last 50 opened transcripts, read-only, no audio; cleared when the server changes). Other sections open the web console.

### Host helper service

The web app runs in Docker and cannot write `~/.local`, so the host helper does installs and actions.

| Platform | Installed as | Check |
|---|---|---|
| Linux | systemd user service `whisper-asr-helper.service` (XDG autostart without user systemd) | `systemctl --user status whisper-asr-helper` |
| macOS | LaunchAgent `~/Library/LaunchAgents/local.whisper-asr.helper.plist`, log `run/helper/helper.log` | `sh scripts/install-helper-service.sh --status` |

- `make down` stops the helper but leaves it enabled for the next login.
- macOS protects `~/Documents` from login items, so the agent runs a small signed launcher, `~/Applications/Whisper ASR Helper.app` (built from `dictate/mac/helper-launcher/`). Click **Allow** when macOS asks for Documents access. If you deny it, `make up` falls back to a session-only helper; see `~/Library/Logs/whisper-asr/`.
- Remove with `sh scripts/install-helper-service.sh --remove` (add `--keep-launcher` to keep the app).

## Testing

All suites run in Docker; `make test-all` runs them together (plus `make dictate-test` on macOS).

| Command | Covers |
|---|---|
| `make test` | Backend (pytest in the app image) and the Paradee companion |
| `make web-test` | Web UI (vitest) and `tsc` |
| `make helper-test` | Host helper, installers and the macOS launcher |
| `make agent-test` | Remote worker agent script |
| `make dictate-linux-test` | Linux dictation |
| `make dictate-test` | macOS dictation (Swift), on a Mac |
| `make ha-test` | Home Assistant voice end to end |

Individual shell and Python suites:

```sh
python3 -I dictate/linux/test_whisper_dictate.py
sh dictate/linux/test_dictate.sh
sh worker/test_dictate_install.sh
sh worker/test_host_helper.sh                      # also runs the two installer suites
sh scripts/test_install_helper_service.sh          # systemd / XDG / LaunchAgent installer, stubbed launchctl
sh scripts/test_helper_launchagent_e2e.sh          # installer + real helper + fake launchd
sh dictate/mac/helper-launcher/test_launcher.sh    # macOS launcher signals and exit status
```

Shell tests stub every tool and use a scratch `HOME`. In Docker, run them with `docker run --init` so finished stub processes are reaped.

### Home Assistant voice test

`make ha-test` checks the whole Wyoming setup in Docker. It starts a throwaway app (own network and volume, no published port), a throwaway text-to-speech companion and a fake LM Studio, creates four listeners mirroring yours, runs the checks and removes everything, also on failure or Ctrl-C. Speech-to-text uses your live GPU worker read-only and only while it is idle; your live app and its data are never touched.

```sh
make ha-test                             # table; exit 0 = passed, 1 = a check failed, 2 = could not run
make ha-test ARGS="--json report.json"   # also a JSON report (--json - prints it)
make ha-test ARGS="--worker throwaway"   # a throwaway GPU worker (needs free VRAM)
make ha-test ARGS="--tree"               # run the checkout's app/src instead of the image's code
make ha-test ARGS="--live"               # read-only, against the real listeners
```

Checks:

- Describe/info languages.
- Speech-to-text in English and Arabic on clean, quiet (-25 dB) and far-field clips, under a word/character error limit, with the far-field level tag present.
- Warm latency p50 ≤ 0.5 s and p95 ≤ 0.9 s; the cold first request is reported separately.
- Noise-only clips return no text.
- Text-to-speech sample rate and length; Arabic numbers read as words.
- A client outside the allowlist is refused; a fifth connection on a full listener is refused; a wrong sample width, rate or channel count gets `bad_format`; a Home Assistant language-hint mismatch is recorded.
- The LM Studio proxy answers a small chat with a key and refuses one without.

`--live` sends noise, text-to-speech and bad-format probes to the real ports; speech clips only with `--allow-history`, because listeners that keep History would save them. It never changes a setting and needs a client the listeners' allowlist accepts. The clips are synthetic fixtures in `scripts/ha_e2e_data/`.
