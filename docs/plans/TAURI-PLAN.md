# Tauri plan — the web console in a desktop window for Linux (and later other systems)

> **Purpose:** Plan for wrapping the web console in a Linux desktop window with Tauri. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> Architect, **20 Nov 2026**. Planning only: nothing is built, spiked or committed. Owner request (20 Nov): "let the
> architect work on the Tauri app". Direction (decisions.md, 20 Nov): the Mac console is **native first**
> (`docs/plans/P12-DESKTOP-PLAN.md`, branch `p12native`, ≈ 127 agent-days), **then Tauri**; Q25: "Linux gets L1 only;
> Tauri gives Linux a console later". Costing base: `docs/plans/P12-TAURI-VS-NATIVE.md` §4.3 (Tauri ≈ 49, of which ≈ 20
> was server + Mac sign-in + L1 work that the native plan now carries). This plan does **not** edit the native plan,
> `docs/API-CONTRACT.md` or any code. Placeholders only: `192.168.1.50`, `gpu-laptop`, `app.local`, `/Users/you`.

## 1. Purpose, audience, platforms

With a native Mac console coming, a Tauri app has one job: **give the computers that are not the Mac the whole web
console in its own window** — same pages as the browser (`web/src`), plus what a browser tab can't do: the console
password kept in the system keyring, certificate pinning for a self-signed server, saved copies when the server is
down, its own launcher entry, and one click from the dictation tray.

| Platform | Recommendation | Why |
|---|---|---|
| **Linux (the laptop, KDE Plasma 6, x86_64)** | **Yes — the target** | Today it has only the GTK 4 tray app + L1 sign-in page; the console is a browser tab |
| Windows | **Not now** (option TW, ≈ +7) | No Windows machine in the project. The design below keeps nothing Linux-only in the shell, so it can be added later |
| macOS | **No** | The native console (N0–N13) covers the Mac. A Tauri Mac app would be a third Mac app and needs Rust on the Mac host (§3.3) |

## 2. Architecture

### 2.1 Shape (3 lines)

A small **Tauri 2** app (`desktop/`) opens one window on `http://127.0.0.1:<port>/`, served by a **loopback proxy
inside the app** that forwards every request to the paired server over a **pinned TLS** connection and adds the
**console password** (Basic) from the Secret Service. The console itself is **loaded from the server** (not bundled),
so it is always the server's own version. The tray, dictation, pairing for dictation and calendar sign-in stay in the
GTK 4 app.

### 2.2 Bundled vs loading the server URL — load from the server (through the proxy)

| | Load the server's console (chosen) | Bundle `web/dist` in the app |
|---|---|---|
| Version match | Always the server's UI + API | App and server drift; needs an update for every web change |
| Web changes | None for the API: `web/src/api/client.ts` calls relative `/api/...` and `EventSource("/api/events")` | Every `fetch`, `EventSource`, `<audio src>` and download link must get a base URL; the server needs CORS + credentials |
| Pin + Basic | Done once in the proxy for all requests (fetch, SSE, audio Range, downloads, uploads) | Still unsolved: page requests to a remote origin go through the web view's own TLS |
| Offline | Proxy keeps the last good shell (`index.html` + hashed assets) on disk | Shell always present |

**Why a proxy at all:** wry / Tauri 2 expose no documented server-trust or Basic-auth hook (searched again 20 Nov;
still not confirmed either way — the T0 spike checks the current release). Tauri's custom URI-scheme handler answers
with a whole body, so it can't stream SSE. If T0 finds a real trust + auth hook on WebKitGTK, the proxy shrinks to the
offline shell cache (≈ −3 days).

**Proxy rules** (`desktop/src/proxy.rs`, the new trust boundary):
- Binds `127.0.0.1` only, on a port chosen once and kept in `server.json` (a fixed origin, so the web view's
  IndexedDB saved copies and `localStorage` survive restarts).
- Every request must carry an HttpOnly cookie set by the window's first navigation (`/__desktop/start?t=<random per
  launch>`); anything else gets 403, so other local users/processes can't ride the stored password.
- Forwards only to the paired origin; sets `Host` to it; drops any incoming `Authorization`; adds Basic only when a
  password is stored; streams bodies both ways (SSE, Range, multi-GB uploads, downloads) — never buffers.
- Upstream unreachable → `/` and `/assets/*` from the last good shell on disk; `/api/*` → 503, which the web's
  `isOffline` (`offlineCache.ts`) already treats as offline.

### 2.3 Server pairing — same rules as the Mac / GTK apps

| Rule | Source to match | Tauri |
|---|---|---|
| Identity = SHA-256 of the leaf SPKI; pin per origin | `dictate/linux/gtk4/dictate_gtk4/tls.py`, Mac `TLS.swift` | `desktop/src/pin.rs`: rustls `ServerCertVerifier` with the same five verdicts (pin same → go without hostname check; pin differs → **hard stop**, nothing sent; no pin + CA trusted → go; no pin + untrusted → ask, trust on first use; CA-vouched earlier then untrusted key → changed). Tested against the shared vectors `dictate/testdata/tls_pins.json` |
| Plain `http://` only for loopback | Mac connect gate, `server_url.py` | Same check before saving a server |
| Console password asked once, kept in the keyring | Q5; Mac Keychain `<origin>/#console`; Linux `keyring_store.py` | `keyring` crate (Secret Service / KWallet on Plasma), item per origin, service `com.whisperasr.Console`. No Secret Service → ask each launch, never a plain file (the console password is admin power; unlike the dictation key it gets no 0600 fallback) |
| `app.api` version check | `/api/health` `app.api` (G1) | "Server is newer — update the app" page |
| Forget server | 19 Nov HANDOFF requirement | Deletes the pin, keyring item, shell cache and all web-view data (`clear_all_browsing_data`) |

The connect pages (pair: URL → fingerprint → password; certificate changed; can't reach + *Show saved copies*;
server newer) are the **only bundled UI**: plain static HTML in `desktop/pages/` with the web console's CSS tokens
copied in. No Node build in the app.

### 2.4 Offline saved copies — recover the web code from git

At N3 the native plan deletes `web/src/lib/desktop.ts`, `offlineCache.ts`, the offline banner (p12w-3), the
call-audio note (p12w-4) and the desktop branches in `api/store.ts`, `Shell.tsx`, `NewTranscription.tsx`,
`recorder.ts`, `ExportBar.tsx`, `History.tsx`, `Job.tsx`, `Meeting.tsx`, `Calendars.tsx` (Q23). **Recover them for
Tauri** (reviewed, tested code from ee361db / 19c70eb; rewriting would cost ≈ 7 days):
- Ask the p12native team (via the main session) to make N3's web deletion **one isolated commit**, so T3 is a
  N3 landed as ONE commit (1a1843a, Swift + web together), so T3 restores the web side by path: `git checkout 1a1843a^ -- <the web/ files N3 changed>` then re-applies anything newer, plus small changes — not a whole-commit revert.
- The Tauri window injects `window.whisperDesktop = {platform: "linux", device: <hostname>, bridge: 0, server:
  "<paired origin>"}` with an initialization script — the same flag the WKWebView set, so the same branches light up.
  The page gets **no Tauri IPC** (no `remote` capability), which keeps the attack surface at zero.
- Changes on top of the revert: sign-in buttons need `bridge >= 1` (else the browser note); a `serverOrigin()` helper
  so `lib/constants.ts` `API_BASE`, `PairPanel.tsx` (hostname) and `StorageCards.tsx` (`onLoopback`) show the real
  server, not `127.0.0.1:<port>`; Linux wording for the call-audio note.
- Scope as approved on 19 Nov: History + last 50 opened transcripts, no audio, read-only, write actions disabled,
  cleared on server change.

### 2.5 Auto-start of a local server

**Not on Linux** (question 6). The laptop's app container is `restart: unless-stopped` and must run 24/7 for Home
Assistant; if it is down, the *Can't reach* page says so. The Mac's S8 logic (`LocalServer.swift`) stays Mac-only.

### 2.6 Microsoft / Google sign-in

The Tauri app does **no OAuth**. On Linux, sign-in, tokens (Secret Service) and the 15-min sync live in the GTK 4 app
(L1, native plan §5.5), because it runs all the time and keeps syncing with the console window closed (same reason as
Q11 on the Mac). Server-held accounts use the existing P12 server routes (`oauth/start|finish`), started from L1 too.
In the Tauri window the Calendars page shows the browser branch: device rows read-only + a note *"Sign in from
Whisper Dictate → Calendars"*. Option TB (+3, after L1): the window's buttons call the GTK app through its D-Bus
GApplication action (`gapplication action com.whisperasr.Dictate calendar-signin …`); the result arrives by the
`calendars` SSE topic, so no reply channel is needed.

### 2.7 Relationship to the other apps

| App | Stays | Changes |
|---|---|---|
| Whisper Dictate (Mac) | Everything; native console per `P12-DESKTOP-PLAN.md` | Nothing |
| GTK 4 app (Linux) | Dictation, pill, tray, History page, dictation pairing, L1 sign-in + sync, future call capture (P5 S10) | Tray gets **Open Console…**: start/focus the Tauri app if installed, else open the browser (≈ 0.5 day) |
| Tauri (Linux) | — | The console window only. No tray, no hotkeys, no recording beyond the web's mic (`getUserMedia`) |
| Web console in a browser | Unchanged | — |

## 3. Build and toolchain (host stays clean)

### 3.1 Linux — fully in Docker

`desktop/Dockerfile.build`: `debian:trixie-slim` (same base as `dictate/linux/gtk4/Dockerfile.test`), pinned
packages `libwebkit2gtk-4.1-dev`, `libgtk-3-dev`, `librsvg2-dev`, `patchelf`, `file`, `xvfb`,
`webkit2gtk-driver`; Rust via rustup at the version in `desktop/rust-toolchain.toml`; `cargo install tauri-cli
--locked --version <pinned>`. No Node (connect pages are static). rustls, so no OpenSSL dev package.
- `make tauri-test` (Mac, arm64 image): `cargo test` (pin vectors, proxy rules) + an Xvfb smoke run of the real
  window against a throwaway app container + capture for design checks. `cargo audit` in the same run.
- `make tauri-linux`: `cargo tauri build --bundles appimage` (question 5) into `desktop/dist/`.
- **x86_64 release builds:** the laptop is x86_64, the Mac arm64. Build the release on the laptop with the same
  Dockerfile (**LAPTOP REQUIRED**, native speed). T0 measures `--platform linux/amd64` emulation on Kiri; if a build
  is under ~15 min the Mac can do it too. Cross-compiling arm64 → x86_64 with a WebKitGTK sysroot is rejected (fragile).

### 3.2 Windows (option TW only)

Tauri 2 can build **NSIS** installers on Linux with `cargo-xwin` + `nsis` + `llvm`/`lld` (experimental, "last
resort" per the Tauri docs); **MSI needs Windows** (WiX). So a Windows build fits the same Docker image. Unsigned
installers get a SmartScreen warning; signing needs a paid code-signing certificate (can be applied in Docker with
`osslsigncode`). WebView2 is on Windows 10/11. Testing needs a real Windows PC (owner).

### 3.3 macOS (not recommended)

A Mac build needs Rust + tauri-cli on the macOS host (Xcode CLT is already there for `swiftc`); there is no supported
cross-build from Docker (osxcross needs the Apple SDK and Tauri doesn't support it). Cleanest option if ever wanted:
a project-local toolchain like `.worker-env/` (`make setup-tauri` / `uninstall-tauri`, `RUSTUP_HOME` and
`CARGO_HOME` inside the repo), signed with Whisper Dictate's local identity, no notarisation (owner-only use;
others would need a paid Developer ID). Still an owner call against "never install on the host". CI on GitHub
macOS runners is rejected: GitHub holds a sanitised mirror with its own history, and the signing identity is local.

## 4. Updates, distribution, packaging

| | Choice | Rejected |
|---|---|---|
| Linux package | **AppImage** (any distro; the laptop's distro is not recorded in the repo), installed by `desktop/install.sh` into `~/.local/share/whisper-console/` + `.desktop` entry + icon, the same layout style as `worker/dictate-install.sh` | `.deb` (only if T0 shows the AppImage's bundled WebKitGTK misbehaves on the laptop's NVIDIA/Wayland); Flatpak (sandbox fights Secret Service, loopback and the GTK app's D-Bus action; manifest work for one user) |
| Updates | **None built in.** New build → re-run `install.sh` (LAPTOP-B, like the GTK app). The *Server is newer* page tells when it is needed. shortcut: manual reinstall, upgrade to the Tauri updater (own signing key + hosting) if more users appear | Tauri updater now |
| Windows / Mac | NSIS `.exe` (TW) / `.app` zip like `make dictate-zip` (not recommended) | MSI (needs Windows), dmg |

## 5. Stages

Every build stage: implementer → **qa-engineer** → **code-reviewer** → fixes → commit; **tech-lead** runs the
phase. Builds and tests in Docker only; real KDE / NVIDIA / Secret Service checks are **LAPTOP REQUIRED**.

| Stage | What | Agents | Depends on | Agent-days |
|---|---|---|---|---|
| **T0** | Spikes (throwaway branch): native trust/auth hook in current wry (would drop most of the proxy); proxy streaming SSE + audio Range + 1 GB upload; WebKitGTK mic permission handler (wry `with_permission_handler`, PR 1654) and `127.0.0.1` as a secure context; downloads (`on_download` → `~/Downloads`); HTML5 drag-drop with Tauri's drop handler off; Arabic RTL fonts; amd64 build time under Kiri emulation. **LAPTOP REQUIRED:** window on KDE Wayland + NVIDIA (blank-window / DMABUF issue), Secret Service via `keyring` | backend-dev | — (can start now) | 3 |
| **T1** | `desktop/` scaffold, `Dockerfile.build`, `make tauri-test` / `tauri-linux`, window, single-instance (focus on second launch), external links → browser (opener), downloads, icons | backend-dev | T0 | 3 |
| **T2** | `pin.rs` (shared vectors), `proxy.rs` (§2.2 rules), `server.json` + keyring, plain-http block, `app.api` check, Forget server, connect pages | backend-dev | T1 | 6 |
| **D1** | Design gate (§6) | ui-ux-designer → owner board | T0 | 2 |
| **T3** | restore N3's web deletion by path from 1a1843a^; `whisperDesktop` injection; `bridge >= 1` gate; `serverOrigin()`; Linux wording; offline shell cache; contract "The desktop window" revived for Linux (architect) | frontend-dev + backend-dev | **N3 merged**, D1 | 4 |
| **T4** | `install.sh`, GTK tray *Open Console…*, laptop x86_64 build + install + KDE run (**LAPTOP REQUIRED**) → **owner test** | backend-dev → LAPTOP-B → owner | T2, T3 | 3 |
| QA + review + fixes | ~35 % of T1–T4 | qa-engineer, code-reviewer | | 6 |
| **T5** | README, HANDOFF, tracker | tech-lead | T4 | 1 |
| **Total** | | | | **≈ 28 (± 35 %)** |
| *TB (option)* | *Sign-in buttons via the GTK app's D-Bus action* | *backend-dev* | *L1* | *+3* |
| *TW (option)* | *Windows NSIS build in Docker, Credential Manager, test on a Windows PC* | *backend-dev → owner* | *T4* | *+7* |

Against 19 Nov's ≈ 49: ≈ 20 of it (server sign-in, Mac sign-in/sync, L1) is now in the native plan; recovering the
offline web code saves the ≈ 7 a rewrite would cost, plus ≈ 6 for the proxy shell cache, design and laptop work.

**Timing and collisions with `p12native`:**
- `desktop/` is a new folder; T0–T2 touch nothing p12native touches (`dictate/mac`, `web/src` deletions,
  `docs/API-CONTRACT.md`). **T0 can start now; T1–T2 can run beside N4–N7** with one free agent.
- **T3 must wait for N3** (it reverts N3's web deletion) and should follow it soon, before the web drifts.
- `docs/API-CONTRACT.md` "The desktop window" is marked retired by N0/N3; T3 revives it for Linux. Shared
  server/contract work: none new — the proxy uses today's `/api`, `/api/events`, `/api/health`.
- TB waits for L1 (native plan, after N5). The GTK tray item in T4 is a small change in L1's app; land it after L1
  merges to avoid two branches in `dictate/linux/gtk4` at once.
- Calendar: ≈ 2–3 weeks with 1–2 agents once started; T4 waits on a laptop session.

## 6. Design work (design-review skill, review board)

The console pages are the web console as approved; only the frame differs. New mockups (CURRENT browser vs NEW
window, 2560×1440 and 1280×800, 2×, light + dark, as the p12d set; captures from the real window in Xvfb for the
built check):

| # | Screen | Note |
|---|---|---|
| t-1 | Pair: server URL → *Is this your server?* fingerprint → password once | Words from p12d-02 / 77-x; web look, not libadwaita |
| t-2 | Certificate changed (hard stop), Can't reach (+ Show saved copies), Server is newer | p12d-02 states drawn in the web style |
| t-3 | Offline banner in the window | p12w-3 as approved; check only |
| t-4 | Calendars note *Sign in from Whisper Dictate → Calendars* and the Linux call-audio note | p12w-1 / p12w-4 variants, wording only |
| t-5 | GTK tray *Open Console…* item | One menu line; quick CURRENT vs NEW |

No tray, no custom title bar (KDE draws the decorations).

## 7. Risks and trade-offs

| # | Risk | Mitigation |
|---|---|---|
| 1 | The proxy holds the password: a local process could use it | 127.0.0.1 only, per-launch cookie, paired origin only, incoming `Authorization` dropped; code-reviewer checks it as a trust boundary |
| 2 | WebKitGTK blank window on NVIDIA + Wayland | T0 on the laptop; `WEBKIT_DISABLE_DMABUF_RENDERER=1` in the launcher if needed; `.deb` with the system WebKitGTK as fallback |
| 3 | Mic refused silently if the Tauri release lacks the permission handler | T0; else the mic stays a one-click browser action (as the Mac had before N7) |
| 4 | N3 deletion revert conflicts if the web keeps changing | N3 was one commit (1a1843a): restore web/ by path; T3 soon after N3 |
| 5 | Saved copies = meeting text on disk | Same approved scope (50, no audio, read-only), web-view data dir, cleared on Forget/server change |
| 6 | Rust/Tauri upkeep, a third Linux UI process | Pinned toolchain, `cargo audit` in `tauri-test`; the console pages are shared, so each web feature costs ≈ 1.1 W |
| 7 | x86_64 builds need the laptop | Same Dockerfile; Mac does everything else |
| 8 | Fixed proxy port taken by something else | Pick a free one and rewrite `server.json`; saved copies of the old origin are lost (said on the page) |

**Rejected:** bundling `web/dist` (version drift, CORS, pin not solved); a custom URI scheme instead of the proxy (no
SSE streaming); OAuth in Rust (duplicates L1, stops syncing when the window closes); a Tauri tray (the GTK app has
one); Tauri on the Mac (native console); Flatpak; the Tauri updater now; Stronghold (its own vault, not the keyring,
fails Q2/Q5). **Cheaper alternative, not chosen because the owner asked for Tauri:** a WebKitGTK 6.0 window inside the
GTK 4 app reusing `tls.py` / `keyring_store.py` (≈ 10 days, libadwaita frame, no Rust, but Linux-only forever)
— question 2.

## 8. Testing strategy

| Level | What |
|---|---|
| Unit (`make tauri-test`, Docker) | `pin.rs` on `dictate/testdata/tls_pins.json` (all five verdicts); proxy: cookie required, wrong origin refused, `Authorization` stripped/added, `Host` rewritten, SSE and Range streamed unbuffered, 503 for `/api` when down, shell served offline; `server.json` + keyring on a private Secret Service bus (as the GTK tests do) |
| Web (`make web-test`) | Reverted offline/desktop suites green; `bridge >= 1` gate; `serverOrigin()` in the three call sites; browser branches unchanged |
| Integration (Docker, Xvfb) | Real window against a throwaway app container with a self-signed cert + password: pair, pin change stop, SSE live update, play + seek, download, upload a real `~/Downloads` recording, stop the container → saved copies → Try Again |
| Laptop (LAPTOP REQUIRED) | KDE Wayland + NVIDIA render, KWallet, mic, tray *Open Console…*, install/uninstall |
| Owner test | One page after T4 (≈ 10 steps) |

## 9. Open questions for the owner

Seven questions → put them on a decision-questions page, link only in chat.

1. **Platforms.** **Recommended: Linux only now**; Windows later (TW, ≈ +7) only if you use a Windows PC; no Tauri
   on the Mac (the native console covers it, and a Mac build needs Rust on the host).
2. **Linux console as Tauri (this plan, ≈ 28) or a web-view window inside the GTK 4 app (≈ 10, Linux only, no
   Rust)?** **Recommended: Tauri**, as you directed, because it keeps Windows open; choose the GTK window if Linux
   will be the only other system.
3. **When to start.** **Recommended:** T0 spikes now (3 days, one agent, no overlap with p12native), T1–T2 beside
   N4–N7, T3 right after N3 merges. Alternative: wait until the native plan finishes (months later).
4. **Calendar sign-in in the Tauri window.** **Recommended:** a note pointing to Whisper Dictate → Calendars (0 days);
   the buttons-in-window version (TB, +3) after L1 if you want it.
5. **Linux package.** **Recommended: AppImage** with a small install script, reinstall for updates; `.deb` only if
   the AppImage misbehaves on the laptop. (Which distro is the laptop on?)
6. **Auto-start the laptop's app container from the window?** **Recommended: no** — it already runs 24/7 for Home
   Assistant; the window just says it can't reach it.
7. **Auto-update.** **Recommended: none now** (one user; reinstall like Whisper Dictate), the Tauri updater later if
   others use it.

---
Not checked: nothing was spiked or run; the wry trust/auth hook, the WebKitGTK mic handler and the Windows
cross-build are from docs and issue threads only (T0 settles them). Risk: T3 depends on N3 landing its web deletion
as one commit — ask the p12native team now.
