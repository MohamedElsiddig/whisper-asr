# Operations reference

Detailed setup and behaviour notes moved out of the README (20 Dec). The API is specified in [API-CONTRACT.md](API-CONTRACT.md).

## Machine setup and models

**This machine:** `make up` also starts a small host helper (`worker/host-helper.sh`, plain `sh`, nothing installed; `make down` stops it). Through it the app's **This machine** card shows what it detected (OS, chip, memory, LM Studio and its models, the worker state) and can **Set up this Mac as a worker** (a Python env in `.worker-env/` in the app folder, ~2 min, or reuse an existing `~/whisper-env`), start or stop the worker, or **Remove worker from this machine** (removes `.worker-env/` only; models, recordings and jobs stay). The helper only accepts a fixed list of actions from the local app, through `run/helper/requests/`.

**Another machine (remote worker, backend built 2026-10-28):** the app can print one command that sets a worker up on a second machine and calls back with a one-time code — `worker/agent/install.sh`, served at `GET /api/worker/install.sh`. It needs a checkout of this repository on that machine (`--repo`), prints its prerequisites instead of installing them unless you pass `--allow-packages`, writes the app-issued token into `worker/cuda/.env` (mode 600, an existing file kept as `.env.bak`), and never adopts a worker that is already running there (a non-default `--port` gets its own container/project). A machine that cannot build `whisper-asr-api:local` (it derives from the undistributed `whisper-asr:cuda`) takes `--image <published worker image>`: that is written into the same `.env` as `WORKER_IMAGE`, pulled, and started with `up -d --no-build` — nothing is built there. The app image is the same hook: `APP_IMAGE=<published app image> docker compose pull app`. Neither image bakes a `.env`, model weights, recordings or transcripts (`python3 scripts/check_build_context.py` proves it). Plain HTTP on your LAN; the console card for it is not built yet. Contract: `docs/API-CONTRACT.md` → "Remote worker setup (#50 · S1)".

> **Published: `mohamedelsiddig/whisper-asr-cuda-worker:latest` = `:2026-10-28-slim`, digest `sha256:4e8e315de6c8c49092b669471c177ac0895b9cb488b0de8c70a7cc84c17069e5` (**6.12 GB** uncompressed / 3.21 GB compressed, linux/amd64); the 10.5 GB `:2026-10-28` image was deleted from the registry; the app image stays local**
> The built-in text model in it is compiled for **sm_89** (Ada, RTX 40-series). `worker/cuda/Dockerfile.api` takes `--build-arg CUDA_ARCHS=` (compose: `${CUDA_ARCHS:-89}`) and the #50 remote agent reads the card's compute capability and builds with it, so a non-Ada machine compiles its own image instead of needing a huge multi-arch one. Whisper runs on any NVIDIA card; only the built-in clean-up needs kernels for that GPU.
> The app's printed command still carries no `--image` (follow-up): add `--image mohamedelsiddig/whisper-asr-cuda-worker:latest` by hand until it does.

**No speech on your mic:** for call recordings (2 channels) where your microphone picked up nothing real, the job says "No speech detected on your mic" instead of showing invented lines; the hidden lines can still be shown.

**Choosing a model:** System → Workers & models sets the default for final transcripts and for Live (both Turbo by default; Live can also use Cohere on the GPU worker). You can also pick the model per upload or recording, next to Language and Worker. A model that is resident can be freed without touching its files (**Unload** in the header pill, or on its row), and a model can be taken off the disk to reclaim the space (**Remove from disk** — recordings and transcripts are not touched); the built-in clean-up model has the same two actions on its Text model card. To compare, open a finished job and run it again with the other model (**Compare**). It shows the % of words that differ and the changed names. **Use Large-v3 transcript** (or Turbo) swaps the transcript and keeps the old one as a variant; the original is never deleted.


The app binds to **127.0.0.1 only** by default. Provider keys are stored in the app's Docker volume and are never shown again in full. `.env` is git-ignored.

### Generated documents folder (Linux ownership)

Documents are copied to `~/Downloads/whisper-asr/`. On Linux that folder and everything in it must be owned by you, never root. `make init` creates it as you and writes `APP_UID` / `APP_GID` (from `id -u` / `id -g`) to `.env`; the app container then runs as that uid (compose `user:`), and a one-shot `volume-init` step makes the app's own data volumes writable for it (a no-op at uid 1000, which is also what the Mac uses). If the folder already holds root-owned files (Docker created it before `make init`), repair it once with `make fix-output-owner` (a throwaway container over that one folder; `DIR=… YES=1` for another folder under your home). A document that could not be copied is flagged in the job's Documents panel with the reason; it still opens in the console. If you change `APP_UID` after the first run, rebuild (`make up`) so the image's user matches. Rootless Docker and user-namespace remapping (`userns-remap`) shift ids: the folder then shows other numbers in `ls -ln`, and `make fix-output-owner` cannot fix that. With rootless Docker your own user is uid 0 inside containers, so set `APP_UID=0` and `APP_GID=0` in `.env` (instead of the values `make init` writes); with `userns-remap`, ask your Docker admin which container uid maps to you. Neither setup is tested here.

### On your local network (optional access password)

To use the console from a phone or another computer, set `APP_BIND=0.0.0.0` in `.env` and run `make up` again. That exposes the app to the whole LAN, so **set an access password first** (Settings, or `PUT /api/settings`). Without one, the UI is open to anyone on the network. To record with the phone's **microphone** you also need HTTPS — see "Record from your phone or another machine" below.

- Once a password is set, the whole app needs it: the UI and static files, `/docs`, `/api` (including the live events stream), `/mcp`, `/v1` and `/openai/v1`. Browsers show the standard HTTP Basic dialog: any username, the password as the password.
- OpenAI-compatible clients use the same password as the API key: `Authorization: Bearer <password>`, or `curl -u <password>: …`. `GET`/`HEAD /v1/models` stays public so healthchecks work.
- Requests from inside the container (loopback) are exempt: the Docker healthcheck and the stdio MCP proxy. Set `AUTH_TRUST_LOOPBACK=0` to turn that off, and also when the container shares the host's network namespace (`network_mode: host`) — then every local request looks like loopback and the bypass protects nothing. The same applies to anything that reaches the gateway address, e.g. LM Studio or Claude Code on the host using `http://localhost:9000/mcp`: they must send the header too (see "Use it from other tools").
- `APP_PASSWORD` in `.env` seeds the password on first boot only. Setting or clearing it in Settings then wins on later boots. `make reset-password` clears it if you are locked out; after 10 failed attempts from one address in 5 minutes that address gets `429 Too Many Requests` for a while.
### Microsoft / Google calendars (optional, P12)
Set `MS_CLIENT_ID` (+ `MS_TENANT`, default `common`) and `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` in `.env` to turn on calendar sign-in from the desktop app. Each account is held on the desktop (it syncs and pushes) or on this server (it syncs every 15 minutes with a read-only token). The values are public-client ids, not secrets of yours; set an access password anyway. Registration steps: `docs/P12-DESKTOP-PLAN.md` section 5.2.

### API keys per client

Give each app its own key instead of sharing the password or one `API_KEY`, so you can see what each one uses and revoke it alone. A key is shown once when you create it (`wak_<id>_<secret>`), scoped to `v1` (`/v1` and `/openai/v1`: transcription, translation, TTS, dictation clean-up), `mcp` (`/mcp`), `lm_proxy` (the LM Studio proxy) and/or `upload` (only `POST /api/jobs`, for the iPhone share shortcut: `docs/IPHONE-SHARE.md`). Create, rename, rotate and revoke them with `POST/PATCH/DELETE /api/keys` (or the **API keys** card in System → Storage & access), then put the key where the client expects an API key:

```sh
curl http://localhost:9000/v1/audio/transcriptions -H "Authorization: Bearer wak_xxxxxxxx_..." -F file=@a.wav
claude mcp add --transport http whisper-asr http://localhost:9000/mcp --header "Authorization: Bearer wak_xxxxxxxx_..."
```

By default `/v1` and `/mcp` stay open exactly as before. Turn on **Require a key** (`PUT /api/keys/require {"v1": true}`, and `"mcp"` likewise) and a request must carry a valid key of that scope, or the access password (which always works, so the dictation apps need no change); from the container itself (loopback) no key is needed. If you already set `API_KEY` in `.env`, it is imported as a "Legacy API_KEY" key and `/v1` keeps requiring it, until you switch the requirement off or revoke that key. The LM Studio proxy's existing key is imported the same way, so Home Assistant keeps working. No key ever opens the console (`/api`): only the access password does. **Keys only protect the API when an access password is set:** with no password the console API (`/api`, including `/api/keys`) is open to anyone on the network, so they could create keys or switch the requirement off. Set a password before exposing the app on a LAN. With `API_KEY` and a password both set, loopback callers are trusted. Details: `docs/API-CONTRACT.md` -> "API keys per client".

- This protects the **app**. The worker ports (native `127.0.0.1:9001`, CUDA `9000`) are not covered. Traffic is plain HTTP — the Basic header is base64, not encryption — so use it on a trusted LAN, or put the app behind HTTPS (see `docs/ARCHITECTURE.md` §8).

### Record from your phone or another machine (optional HTTPS)

Browsers only allow the **microphone** (`getUserMedia`, and with it the call recorder) in a *secure context*: `https://` or `localhost`. `http://<lan-ip>:8010` is not one, so the mic stays blocked there even with a password. Start the optional HTTPS proxy — same app container, one nginx in front:

```sh
make up-tls     # make up + generate a self-signed certificate + start the proxy on :8443
make tls        # the same, when the app is already running
```

Then open **https://<lan-ip>:8443** on the phone (the command prints the address, e.g. `https://192.168.1.50:8443`), accept the certificate warning once, and the mic works.

- **One app, not two.** It is a reverse proxy to `app:9000`: same container, same database, same jobs. Plain HTTP on `APP_HOST_PORT` (`8010`) keeps working unchanged, so `make status`, the stdio MCP config and the OpenAI-compatible clients need no edit. `APP_TLS_PORT=8443` in `.env` changes the HTTPS port.
- **The certificate is self-signed** (`run/tls/server.crt` + `server.key`, git-ignored, 825 days, RSA 2048). It covers `localhost`, this host's name and its LAN addresses. Accept the warning once per browser and device; nothing else is needed. `FORCE=1 make tls` re-issues it with the same private key (for example after the LAN address changed; a device that pinned the key keeps trusting it) and `ROTATE_KEY=1 make tls` makes a new key. `make tls` also writes `run/tls/public/` (the certificate and its key fingerprint, the only part the app container sees). `TLS_HOSTS="10.0.0.5 nas.lan" make tls` adds extra addresses or names. `openssl` runs in a Docker image, so nothing is installed on the host.
- **Works with `APP_BIND=127.0.0.1`.** The proxy reaches the app over Docker's network, so only the HTTPS port is exposed to the LAN.
- **The access password still applies**: proxied requests arrive from the proxy container (not loopback), so they are not exempt. Two consequences: the failed-attempt limiter sees one shared address (ten wrong passwords through the proxy lock it out for everyone for a few minutes), and the app must keep ignoring `X-Forwarded-For` — do **not** start the app with `--proxy-headers`/`FORWARDED_ALLOW_IPS=*`, or a client could claim `127.0.0.1` and skip the password.
- **LAN only.** A self-signed certificate on a home network, not meant to be published to the internet; for that you need a real certificate for a real host name.


## Integrations

**GPU sharing.** Before a clean-up, translation or dictation clean-up on LM Studio, the app checks whether the
text model fits next to Whisper (Off · Smart · Always swap, default Smart; the old "Unload Whisper while cleaning
up" switch is migrated). Smart frees only what it has to — our Whisper first, then LM Studio models this app
loaded — never a model LM Studio is answering for this app, and never another client's model unless you put it
on the "may unload" list. `GET /api/gpu-share` shows the policy, the free memory and the last decisions.

**Home Assistant (Wyoming speech-to-text, backend only — the console card comes later).** The app can serve
Wyoming listeners for Home Assistant's Assist, one port each (presets: `Speak EN` 10200, `Speak AR` 10201, `Assist EN` 10300, `Assist AR` 10302; with the default range 10310-10319 they take the lowest free ports, so set `WYOMING_PORTS=10200-10302` to keep them),
added with `POST /api/wyoming/listeners` and listed by `GET /api/wyoming` (docs/API-CONTRACT.md). Nothing listens
until you add one. To let Home Assistant reach them, add `COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml`
and `WYOMING_BIND=<this machine's LAN address>` to `.env` (see `.env.example`), then give each listener an
allowlist with the Home Assistant box's address. Wyoming has no password; the text is never logged, and it is
kept in History only for a listener with "keep in History" on. On a Mac, Docker Desktop shows a LAN caller as its
own gateway, so an allowlist cannot admit Home Assistant by its address (only "allow any" would): serve Home
Assistant from the Linux laptop where the allowlist works. This machine's own clients on `127.0.0.1` are allowed.
`make dev` publishes the same range. Never set `APP_BIND` for this.

**Network access without editing `.env` (P10 MW3, backend only — the console card comes later).**
`POST /api/wyoming/network {"mode": "lan", "bind": "192.168.1.50"}` (one of this machine's addresses, as listed by
`GET /api/wyoming/network`; Docker and VPN addresses are refused) or `{"mode": "local"}` (turn off: 127.0.0.1 only)
asks the host helper to write those `.env` lines and restart the app (~10 s), with a backup (`.env.wyoming-backup`)
and an automatic rollback if the app doesn't come back. It is refused while a job is transcribing (add
`"wait": true` to apply when it finishes) and never touches `APP_BIND`. Needs the host helper (`make up` starts it)
and an app image that is already built.

**Home Assistant text-to-speech (Wyoming, backend only — the console card comes later).** A listener can also
speak Assist's answers: `Speak EN` (English, **Paradee**, four voices, CPU) and `Speak AR` (Arabic, **Supertonic 3**,
one female voice, on the CPU in the same companion), on 10200 / 10201 by default. 10200/10201 are no longer
reserved (30 Oct), so a range such as `10200-10302` (at most 128 ports) lets Home Assistant's existing Wyoming
entries be reused once the old Piper / voice containers are stopped; a port still in use is refused (`port_in_use`). LFM3-Audio is retired from the app (Supertonic S5): English is Paradee, Arabic is Supertonic 3; a stored English LFM3 listener is moved to Paradee (voice `af_heart`, on/off state kept) and an Arabic one to Supertonic 3 on start-up. Paradee runs in the small always-on `tts-paradee`
container next to the app (no published port). It is optional: `make up` starts it after the app (`make tts-up` alone builds/restarts it; a failed build is only a note), while a plain `docker compose up -d app` leaves it out (compose profile `tts`) — the app then runs normally and English speech answers `offline`. Download the voice models first —
`POST /api/tts/models/paradee-8m-v1.2/download` (8.46 MB), `…/supertonic-3/download` (401 MB, Arabic) — each is pinned and checked against its sha256. Nothing downloads a voice model except that request
(not startup, a listener, a preset or a Test). Home Assistant lists every voice of a listener (in its language) and
the one picked there wins. `POST /api/tts/sample` plays a fixed sentence; `POST /v1/audio/speech` speaks any text (up
to 5000 characters) for OpenAI-style clients. The text to speak is never logged or stored. The first sentence after a model was idle may wait for the companion to load it (up to `TTS_FIRST_BYTE_SEC`, 75 s); later audio
must keep coming within `TTS_ENGINE_TIMEOUT_SEC` (20 s). The companion is capped at 2.5 GB RAM, 4 CPUs and 256
processes (1.5 GB before Supertonic). **Arabic (Supertonic 3):** the companion can also load
Supertonic 3 (`model: "supertonic"` on `/load`, `/unload`, `/synthesize`; no `model` still means Paradee) on the CPU:
voice F1, 8 steps, 2 ONNX threads (`SUPERTONIC_THREADS`, 1-8, spinning off, so English stays fast), one synthesis at a
time, audio resampled from 44.1 kHz to the same `audio/L16;rate=24000`. Its 18 weight files (401 MB, pinned
`Supertone/supertonic-3@724fb5ab`) are never in the image and the companion never downloads them; the app's downloader
puts them into the `tts-models` volume (verified marker, never automatic). The app talks to it through `SupertonicEngine`
(`model: "supertonic"`, voice `ar_female` → F1, parts of at most 150 characters, digits spoken as words); an old
companion image without Supertonic reports `not_supported` — update it with `make tts-up`. Its Python
dependencies are installed from a hash-checked lock (`tts/paradee/requirements.lock`; to
refresh it, build the `builder` stage, `pip freeze --path /install/lib/python3.12/site-packages` inside it and hash
the result from PyPI). See docs/API-CONTRACT.md → "Text-to-speech".

**Home Assistant conversation via LM Studio (proxy, backend only — the console card comes later).** Home
Assistant's **Local LLMs** plugin can talk to LM Studio through the app on port **10320** (`LM_PROXY_PORT`) instead of
LM Studio's own 1234: it reuses the System → Text model LM Studio address and its optional token, needs its own API key
(created when you turn it on with `PATCH /api/lm-proxy {"enabled": true}` and shown once; `POST /api/lm-proxy/key`
rotates it), follows the same allowlist rules as the listeners, and tells GPU sharing which model is answering so it
is never unloaded mid-answer. In Home Assistant use `http://<this machine>:10320/v1` with the key; backend OpenAI
Compatible 'Conversations' (recommended), 'Responses' or Anthropic 'Messages'. The proxy now serves as LM Studio for
any LM Studio or OpenAI client: chat / completions / responses / messages, LM Studio's own `/api/v1/chat`, the `/api/v0`
chat and completions, embeddings, stored responses (read and stop, never delete) and every read under `/api/v0/` and
`/api/v1/` pass; load, unload and download only with "Manage models" on (a load first frees the worker's speech models
on a shared GPU); deletes and LM Studio's settings are never passed. Outside
MCP tools are removed unless allowed; the model can be pinned ("Always use"). It is published by the same
`deploy/compose.wyoming.yml` on `WYOMING_BIND`. Prompts, answers, keys and the token are never logged. See
docs/API-CONTRACT.md → "LM Studio conversation proxy".


The streamed-HTTP MCP server runs on the host, so its requests reach the container through the Docker
gateway rather than loopback: without the header they get `401`. All host-originated clients share that one
source address, so a handful of wrong passwords there locks out every host client (not the LAN, which keeps
its own addresses) for a few minutes.

Tools: `transcribe`, `get_transcript`, `list_jobs`, `generate_documents`, `get_document_instructions`, `save_document`, `health`.

### Testing Home Assistant voice

`make ha-test` checks the whole Wyoming setup end to end in Docker (nothing is installed on the host). It starts a
throwaway app (own network and volume, no published port), a throwaway text-to-speech companion and a fake LM Studio,
creates four listeners that mirror the engines of your real ones (Assist EN, Assist AR, Speak EN, Speak AR), runs the
checks and removes everything again, also on failure or Ctrl-C. The speech-to-text uses your live GPU worker, only
read-only (transcription requests) and only while it is idle; your live app, its settings and its data are never touched.

Checks: describe/info languages; speech-to-text in English and Arabic with clean, quiet (-25 dB) and far-field clips
(word/character error rate under a limit, the far-field level tag present), cold first request reported apart, warm
latency p50 <= 0.5 s and p95 <= 0.9 s; noise-only clips give no text; text-to-speech sample rate and length, Arabic
numbers read as words; a client not on the allowlist is refused; the fifth connection on a full listener is refused;
a wrong sample width, rate or channel count gets `bad_format`; Home Assistant's language hint mismatch is recorded;
the LM Studio proxy answers a tiny chat for a key and refuses a call without one.

    make ha-test                              # throwaway mode, a table, exit 0 (all passed) / 1 (a check failed) / 2 (could not run)
    make ha-test ARGS="--json report.json"    # also a JSON report (--json - prints it)
    make ha-test ARGS="--worker throwaway"    # a throwaway GPU worker instead of the live one (needs free VRAM)
    make ha-test ARGS="--tree"                # run the checkout's app/src instead of the image's code
    make ha-test ARGS="--live"                # read-only, against the real listeners (only when you run it)

`--live` sends noise, text-to-speech and bad-format probes to the real ports; speech clips only with `--allow-history`,
because listeners that keep transcripts in History would save them. It never changes a setting, and it needs a client
the listeners accept (their allowlist). The clips are synthetic fixtures in `scripts/ha_e2e_data/`.

## Dictation (Linux)

Press a shortcut, speak, press it again — or hold the round microphone bubble at the bottom of the screen —
and the text is typed at your cursor by your own Whisper model (P8; KDE Plasma/X11 and Wayland, including
XWayland). A take also ends by itself once you have spoken and then gone quiet for 2.5 s.

**Requirements:** one recorder (PipeWire's `pw-record`), GTK 3 + PyGObject, an AppIndicator typelib
(`AyatanaAppIndicator3` or `AppIndicator3`) and one typing tool (`wtype` or `xdotool`) — the app cannot record,
draw or type without those. Optional extras: `notify-send` for the toasts, the second typing tool, and
`kbuildsycoca6` on KDE for the menu cache. You do not install these yourself: **Enable dictation** checks each one
and installs only the missing ones with your distribution's package manager (pacman, apt, dnf or zypper), asking
for your password in one graphical prompt (pkexec) — or telling you the exact command if it cannot. A missing
extra never stops the install; a missing required piece does, with that command. Nothing else is installed
system-wide: the app lives in `~/.local`, and the only host service is the app's own host helper (below). The Mac
equivalent is the separate Swift menu-bar app.

**Mac (in progress, P8):** `make dictate` builds and signs **Whisper Dictate.app** (menu-bar only, ⌃⌥D dictate,
⌃⌥T translate, same `dictate.conf` as Linux) with the Command Line Tools' `swiftc` — nothing is installed — and
`make dictate-install` copies it to `~/Applications` (verified before it replaces anything). Open it with
`open -b local.whisper-asr.dictate`. Requires macOS 27 on Apple silicon. Today's build has only Start Dictation /
Translate / Quit in its menu; the pill, Settings and the permissions window follow (G1-S3), and the console's Mac
Dictation card after that. Details and the manual check: `dictate/mac/README.md`; tests: `make dictate-test`.

**Console window (0.3.0, P12 native MVP):** *Open Console…* in Whisper Dictate's menu opens a native window: History (search, filters, CSV, retry/delete, live updates), the transcript page (player, Copy, Download .txt/.srt/.vtt/.json to `~/Downloads`), and saved copies when the server can't be reached (History + the last 50 opened transcripts, read-only, no audio, kept in Application Support and cleared when the server changes). Sections not native yet open the web console in the browser.

**One-click setup:** **System → This machine → Enable dictation** checks/installs the system packages, then
installs the app, its desktop entries, autostart and a config file — no terminal, nothing to edit by hand. The card
also shows what is installed, lets you re-record both shortcuts, turn dictation off, or remove it (your settings are
kept unless you tick **Also delete my settings**). Re-running it never overwrites a shortcut you recorded.

- **`Meta+Ctrl+D`** dictates in the language you speak (Auto detection by default; Arabic/English can be
  forced in **Whisper Dictate → Settings → Language**).
- **`Meta+Alt+T`** translates into the target picked in **Whisper Dictate → Settings → Translate target**
  (English by default). English: Whisper transcribes, an English take is typed as is, anything else is translated by
  the **System → Text & documents** text model (local only unless you pick Cloud in **Translate with**; 30 s plus a
  little per character, at most 90 s). If that model is off or fails it is an error, not a switch to Large-v3 —
  set **Translate with → Whisper Large-v3** (download it in **System → Models**) to use Whisper instead. History shows one row
  per take with the English that was pasted; **any other language needs a text
  model** — choose one in **System → Text model** (LM Studio, Ollama, built-in or cloud). A failed
  translation types nothing and keeps the transcript for **Retry**.
- **Changing a shortcut takes effect at once:** after **Apply**, the helper rebinds the chord through KWin's
  KGlobalAccel (clears the stale grab and re-sends the binding until KDE takes it), so you do not have to
  restart the app or the session. Two honest exceptions: on a session with no KDE daemon on the bus the step
  logs `shortcuts: live rebind skipped (<reason>)` and the chord applies at the next sign-in, and a chord KDE
  itself refuses is reported the same way instead of pretending it worked. A chord may
  be modifiers plus a key (`Meta+Alt+D`), or a **single safe key** with no modifier — **`F1`–`F24`**,
  `Print`, `Pause`, `ScrollLock`; a letter, a digit or Space/Enter/Tab still needs a modifier so typing cannot
  start a take.
- **Settings pickers:** `Model`, `Language`, `Translate target` and `When to paste` are the same menu button
  with a scrollable popover list, because a plain combo box closes on the first click on KDE. `Model` keeps a
  text field above its presets, so a model name that is not listed can still be typed.
- **Mic bubble and pill:** at rest the app is a round **56×56 mic bubble** at the bottom of the screen — hold it
  with the mouse to dictate and let go to stop. During a take it expands into the floating 300×56 **pill** (mic
  level, timer, **Stop**), and 5 s after `Done · typed` it collapses back to the bubble instead of vanishing. The
  tray icon carries the same state and has **Start/Stop**, **Translate**, **Copy last transcript**, **Settings…**
  and **Quit**. Starting from the tray is fine; the shortcut is the better path because it keeps the focus in
  your current text field.
- **Stop after silence:** once a take has heard speech, 2.5 s of quiet ends it and transcribes it (the pill reads
  `Auto-stopped · 3.2 s of audio` meanwhile). It never stops a take that has not heard anything. **Whisper
  Dictate → Settings → Dictation → Stop after silence** turns it off or changes the seconds; `0` means never
  stop by itself. **Settings → Pill → Mic bubble** hides the bubble, so nothing is on screen until a take runs.
- **Three desktop entries** are installed by the installer: the visible **Whisper Dictate** app entry
  (opens the tray/settings, no shortcut chord), a hidden **dictate** entry whose `Exec` is
  `whisper-dictate --toggle` and carries the first chord, and a hidden **translate** entry
  (`--translate`) carrying the second. KDE reads `X-KDE-Shortcuts` from them; after a change the helper
  runs `kbuildsycoca6`. The chord is on the entry KDE actually launches, which is why the shortcut starts
  a take.
- **Typing:** `wtype` is tried first. KWin (Plasma 6) does not implement the virtual-keyboard protocol, so
  on KDE/Wayland the app falls back to `xdotool` for XWayland-focused windows, then to the GTK clipboard
  (the pill reads `Done · copied` and a toast asks for Ctrl+V). Native Wayland windows may still need that
  manual paste; the fix (KDE's Remote Desktop portal, nothing to install) is built, with `ydotool` as an
  optional fallback. The spike that asks KDE for keyboard-only control **passed on the owner's session**
  (`KEYBOARD-ONLY=yes`, `RESTORE no-dialog=true`, both chords pasted the marker twice), and the app now **pastes
  through the portal**: the transcript goes on the clipboard and the portal presses **Ctrl+V** (or `Shift+Insert`,
  chosen in Settings) at the cursor, so native Wayland windows work. Consent is asked once and remembered; the
  Settings **Paste at the cursor** row shows `Ready` / `Not allowed yet` / `Not available` / `Off` with
  **Allow now** / **Revoke**. When the portal is unavailable the app keeps today's chain (wtype → xdotool →
  clipboard). The one-command check is still available as `whisper-dictate --portal-test [--restore]`.
- **Host helper:** the web app runs in Docker and cannot write `~/.local`; a small host helper
  (`worker/host-helper.sh`) does the install/actions. `make up` installs it as a **systemd user service**
  (`whisper-asr-helper.service`) so it starts at login; check with
  `systemctl --user status whisper-asr-helper`. `make down` stops it but leaves it enabled for the next
  login. Without user systemd an XDG autostart entry is written instead. On macOS `make up` installs a
  per-user **LaunchAgent** instead (`~/Library/LaunchAgents/local.whisper-asr.helper.plist`, started at login,
  restarted only after a crash; log `run/helper/helper.log`). macOS protects `~/Documents` from login items, so the
  agent runs a tiny signed launcher, `~/Applications/Whisper ASR Helper.app` (built from
  `dictate/mac/helper-launcher/` with the Command Line Tools, rebuilt only when its source changes), which starts
  the helper. The first time, macOS asks to let **Whisper ASR Helper** access the Documents folder: click **Allow**
  (if you deny it, `make up` falls back to a helper for this session only; see `~/Library/Logs/whisper-asr/`).
  Check with `sh scripts/install-helper-service.sh --status`, remove with `--remove` (add `--keep-launcher` to
  keep the app).
- The app itself is `dictate/linux/whisper-dictate` (GTK3 mic bubble + pill, tray icon, settings window, single
  instance; `--self-test`). A headless `dictate.sh` fallback is installed alongside for SSH/no-display
  use. Config: `~/.config/whisper-asr/dictate.conf` (0600); log:
  `~/.local/state/whisper-asr/dictate.log` (never the transcript or the password).

More: `dictate/linux/README.md`; tests: `python3 -I dictate/linux/test_whisper_dictate.py`,
`sh dictate/linux/test_dictate.sh`, `sh worker/test_dictate_install.sh`. Host helper:
`sh worker/test_host_helper.sh` (also runs `worker/test_dictate_install.sh` and
`scripts/test_install_helper_service.sh`, the systemd / XDG / macOS LaunchAgent installer with a stubbed
`launchctl`; run that one alone with `sh scripts/test_install_helper_service.sh`);
`sh scripts/test_helper_launchagent_e2e.sh` (installer + real helper + fake launchd; on a Mac with the real
launcher) and `sh dictate/mac/helper-launcher/test_launcher.sh` (macOS: the launcher's signals and exit status). Shell tests stub every tool and
use a scratch `HOME`; in Docker run them with `docker run --init` so finished stub processes are reaped.

