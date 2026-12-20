# P12 — Tauri vs the native plan: cost comparison

> **Purpose:** Cost comparison of a Tauri desktop app versus the native plan. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> Architect, 18 Nov 2026. **Comparison only — nothing is decided, built or committed.** Base: `docs/plans/P12-DESKTOP-PLAN.md`
> (native plan, ≈ 210 agent-days) and `design/whisper-ui/decisions.md` → "P12 desktop app — owner answers", "P12
> follow-ups", "P12 MVP 1 design (p12d)". Placeholders only: `192.168.1.50`, `gpu-laptop`, `app.local`, `/Users/you`.
> Effort = agent-days including design gate and QA + review (~35 %); ± range per row. Calendar time assumes 3–4 agents,
> effective parallelism ≈ 2.5 (design gates, QA and review chain the stages), 5 working days a week, owner waits excluded.

## 1. Summary

The native plan rebuilds the console screens twice more (SwiftUI, GTK 4) and every future feature three times. A
**web view** shows the existing React console in a native frame. That costs about a quarter of the native plan,
and new web features reach the desktop at no extra cost. The trade: the window looks like the web console, not
the approved native p12d designs. Tauri is one way to build that frame. It does **not** replace Whisper Dictate
(call capture via process tap, hotkeys, pill, always-on calendar sync) or the GTK 4 app, so on the Mac it would be
a third app and a new Rust toolchain. A web view inside the two apps we already have does the same job for less.

## 2. Owner decisions that hold in every option

Sign-in to Microsoft/Google only from the desktop app (system browser + loopback + PKCE) · tokens on the device
first (Keychain / Secret Service), server-held as a per-account choice · the Mac and the laptop each connect their
calendars · personal Google + Microsoft (calendar only) · new features ship on the web first · the web console stays
for browsers. **In every option the device-side sign-in, sync and Teams/Meet import live in the always-running
menu-bar apps** (Whisper Dictate on the Mac, the GTK 4 app on Linux). Those apps already hold the pairing, pinning and
Keychain / Secret Service code, and they keep syncing while the console window is closed (Q11).

## 3. Sunk work (already live, 120cf38)

| Built | Native | Web view in our apps (2b) | Tauri (2 / 3) |
|---|---|---|---|
| S0 contract, S1 spikes, S2 p12d design gate (≈ 9 days) | used | contract + spikes used; p12d-02/06/07 used, p12d-01/03/04/05/08 (native look) **dropped** | same as 2b |
| S3 server: `held`, `oauth/config`, `PUT …/events`, `oauth/start`/`finish`, fakes (≈ 7) | used | used | used |
| S4 Mac: `DictateConsole` (465 lines: window, sidebar, connecting states, History table), `testdata/console/history.json` (≈ 12) | used | window, activation policy, password sheet, pin stop and "can't reach" **kept**; sidebar + History table **removed** (≈ 4 days lost) | **all dropped** (Tauri has its own window; connecting states rewritten in Rust/web) |

## 4. The options

### 4.1 Option 1 — Native (current plan), remaining after S3/S4

| Part | Agent-days | ± |
|---|---|---|
| Mac MVP 1 remaining (G2 Transcript 6, G3 Meetings 5, G4 Transcribe 6, sign-in + device sync + Teams/Meet device import 6, + QA) | **31** | 30 % |
| Server remaining (server-mode Graph/Google sync loop, P5 §7.6 import routes) | **7** | 30 % |
| Linux L1 (sign-in + sync page in the GTK 4 app) | **5** | 30 % |
| Mac MVP 2 (G5 Notes, G7 Dictation + People, G8a System basics) | **27** | 30 % |
| Mac full (G6 job tabs, G8b admin System) | **40** | 30 % |
| Linux console (all groups ≈ 0.8× Mac) + LAPTOP-B test days | **77** | 30 % |
| **Total remaining** | **≈ 187** (Mac to full ≈ 110) | |

Calendar: Mac MVP 1 ≈ 3 weeks; Mac full ≈ 9 weeks; Linux finished ≈ 13–15 weeks (Linux runs in parallel after MVP 1).
**Each future feature:** web W + Mac ≈ 0.9 W + Linux ≈ 0.75 W + shared vectors + a design gate for each → **≈ 2.7 W**.
"Web first, catch up in batches" (Q12) makes this cost arrive later. It does not make it smaller.

What the owner sees: real SwiftUI / libadwaita windows (the approved p12d look), native tables, menus and text sizes.
Until G8b ships, admin screens open in the browser.

### 4.2 Option 2b — Web view inside the existing apps (no Tauri) — *added: same idea as Tauri, cheaper*

The Mac: Whisper Dictate's S4 window gets a `WKWebView` with the console, loaded from the paired server. The pin uses
the server-trust challenge, and the console password comes from the Keychain as the answer to the server's Basic
challenge (`auth.py` sends `401` + Basic). Linux: the GTK 4 app gets a WebKitGTK 6.0 (GTK 4) window with the same
logic, reusing `tls.py`, `keyring_store.py` and `server_state.py`. The web page calls "Sign in on this Mac" and
"From Teams…" through the in-process script message bridge (`window.webkit.messageHandlers`; WebKitGTK has the same
API), so no URL scheme or IPC is needed.

| Part | Agent-days | ± |
|---|---|---|
| Spikes: WKWebView server trust + Basic challenge for `fetch` **and** `EventSource`; mic `getUserMedia`; WebKitGTK 6.0 TLS-error/auth/permission signals on KDE (**LAPTOP REQUIRED**) | 2 | — |
| Mac window: web view in the S4 window, remove the S4 sidebar/History, downloads (`WKDownloadDelegate` → `~/Downloads`), external links → browser | 3 | 30 % |
| Linux window (optional, owner question 4) | 3 | 40 % |
| Web console changes for an embedded window: detect the shell, hide browser call capture (`getDisplayMedia`) and point to the native recorder, show device-held rows on the Calendars page, add the bridge calls | 4 | 30 % |
| Design gate (web Calendars device rows + "Sign in on this Mac", embedded window states) | 1 | — |
| QA + review | 5 | — |
| Shared with the native plan: server remaining 7, Mac sign-in/sync/import 8, Linux L1 5 | 20 | 30 % |
| **Total** | **≈ 38** (≈ 35 without the Linux window) | |

Calendar ≈ 3–4 weeks. **Each future feature ≈ 1.05 W** (a quick look in the window; nothing is rebuilt). No new
toolchain: swiftc as today on the Mac, Python in the existing GTK 4 tests image.

### 4.3 Option 2 — Tauri v2, server still separate

A new Tauri app (Rust + the system web view: WKWebView on the Mac, **WebKitGTK 4.1, which is GTK 3 based**, on
Linux) loads `web/dist` bundled in the app.

- **Whisper Dictate, recommended:** keep it for dictation, call capture and calendar sync, with Tauri only for the
  console window. Merging the menu-bar app into Tauri means rewriting about 28k lines of Swift, including the Core
  Audio process tap, which has no Tauri plugin. That is roughly 60–90 days, so it is rejected.
- **Remote server, pin and password:** wry exposes no documented server-trust or Basic-auth challenge hook (not
  confirmed either way, §7). So Tauri needs a Rust loopback proxy at `127.0.0.1:<random>`: rustls with an SPKI pin
  check, the Basic header added, and SSE passed through. The pairing code and the password in Keychain / Secret
  Service (via the `keyring` crate) are rewritten in Rust.
- **Native extras:** tray is in core, plus the plugins notification, single-instance, deep-link, autostart, opener
  and dialog. Stronghold is its own password-protected vault file, not the Keychain, so it does not meet Q2. Use the
  `keyring` crate or a community plugin.
- **S4 Swift console:** dropped.

| Part | Agent-days | ± |
|---|---|---|
| Spikes: the 2b items + loopback proxy with pin + SSE; WebKitGTK mic permission handler; HTML5 drag-drop vs Tauri's own drop handler; Arabic RTL + fonts in WebKitGTK on KDE (**LAPTOP REQUIRED**) | 3 | — |
| Shell: window, single-instance, deep links (`whisperasr://job/<id>`), notifications, window state, icons, Mac build on the host + Linux build in Docker, `.app` with the local signing identity, AppImage/deb | 4 | 40 % |
| Connection: Rust proxy (pin, Basic, SSE), pairing import, keyring, connecting states as web pages | 6 | 40 % |
| Web console changes for an embedded window (as 2b, plus Tauri downloads/save dialog) | 4 | 30 % |
| Bridge to the menu-bar apps (separate processes): a "Sign in on this Mac" / "From Teams…" URL scheme in Whisper Dictate and the GTK 4 app + web Calendars rows | 3 | 30 % |
| Design gate | 2 | — |
| QA + review | 7 | — |
| Shared (server 7, Mac sign-in/sync/import 8, Linux L1 5) | 20 | 30 % |
| **Total** | **≈ 49** | 40 % |

Calendar ≈ 4–5 weeks. Each future feature ≈ 1.1 W. Plus a third app to keep up, and Rust/Tauri upgrades.
**Host rule:** a Mac Tauri build needs Rust + cargo + tauri-cli **on the Mac host** (no practical cross-build from
Docker). CLAUDE.md says "never install on the host", so that is an owner call.

### 4.4 Option 3 — Tauri + the Python server as a sidecar (= B)

Tauri's `externalBin` sidecar runs the FastAPI server, which is frozen with PyInstaller (or Nuitka) into a binary
named per target triple (`…-aarch64-apple-darwin`, `…-x86_64-unknown-linux-gnu`), so each platform and arch is a
separate build. The same sidecar could also be started by Whisper Dictate, so Tauri is not needed for this.

| Item | What it takes |
|---|---|
| Dependencies | numpy, onnxruntime (fastembed, sherpa-onnx), yt-dlp, mcp, anthropic, openai + **system binaries the image has today: ffmpeg, chromium (notes PDF export, `notes_export.py`), fonts, tzdata** + the fastembed and sherpa models baked into the image. Expect ≈ 0.5–0.8 GB; chromium alone ≈ 0.3 GB unless PDF export changes |
| Container-shaped code | `/data`, `/output`, `/host-run`, `/tls-public`, `/host-helper/requests`, `HOST_HOME`, `ALLOWED_DIRS` path mapping, `chromium_path`. All move into `config.py` defaults for a native run. The host helper is no longer needed |
| Data | `app.db` + data sit in the Kiri volume `whisper-data`. A one-time migration (stop the container → copy out → `~/Library/Application Support/Whisper ASR/` → check → keep the volume as the rollback) has a risk: two servers on port 9000 if the container is not stopped |
| Mac MLX worker | Already native (`~/whisper-env`, 2.5 GB). Keep it as is and do **not** pack MLX into the sidecar |
| Laptop | Must serve Home Assistant/Wyoming 24/7 with no desktop session, so a desktop-app sidecar does not fit: **the laptop keeps the Docker app + the CUDA worker container.** B is therefore Mac only, and the server then has **two packagings to maintain** (Docker on the laptop, frozen binary on the Mac) |
| Still served | `/v1`, MCP, LM proxy, Wyoming. Ports are bound by the process itself, not by compose. The TLS proxy (nginx `app-tls`) moves to uvicorn's own TLS. The Paradee TTS companion stays a container or "Speak" goes offline |
| Lifecycle | The server must keep running while the window is closed (dictation, HA, MCP), so it needs a login item, health checks, a restart on crash and logs |
| Signing / updates | Every `.so`/`.dylib` inside the `.app` is signed with the local identity. Notarisation is needed only to give the app to others (paid Apple Developer ID). The Tauri updater needs its own signing key, and on Linux it only updates AppImage. For one owner, rebuild and reinstall as today |
| Memory | No Kiri VM for this app on the Mac (the real gain); the Python process itself is the same size |

| Part (Mac only) | Agent-days | ± |
|---|---|---|
| Change the code and config from container paths to native paths | 6 | 50 % |
| Freeze the server (PyInstaller onedir; the build itself needs Python on the host, the same host-rule issue) | 5 | 50 % |
| Sidecar lifecycle (login item, port, health, restart, logs) | 3 | 40 % |
| Data migration + rollback | 3 | 40 % |
| PDF export without a bundled chromium (the web view's print-to-PDF, or bundle it) | 2 | 50 % |
| Signing all binaries, size check, packaged smoke test | 4 | 40 % |
| QA + review | 8 | — |
| **B on top of option 2** | **≈ 31** | 50 % |
| Linux sidecar (not recommended, see Laptop row) | +10 | |

**Option 3 total ≈ 80** (49 + 31). Calendar ≈ 7–8 weeks, because B is mostly sequential. Ongoing cost: every new
Python or system dependency needs a packaging check (≈ 0.5 day), and there are two server deployment paths.
**Cheaper independence (option A):** Whisper Dictate checks `/api/health` at launch and runs `docker compose up -d`
(Kiri) if the server is down. That costs about 3 days, keeps one server build, and keeps the Docker-only rule.
Option C (no server) means rewriting about 48.5k lines of Python in the client, so it is not costed further.

### 4.5 Option D — offline cache (on top of any option)

| On top of | How | Agent-days |
|---|---|---|
| Native | Swift and Python caches of the History list + opened transcripts, read-only banner, vectors | ≈ 13 (Mac 7 + Linux 6) |
| 2b / Tauri | In the web app: `api/store.ts` keeps the History list + opened jobs in IndexedDB (the web already uses IndexedDB for crash backup) and shows a read-only "Offline" banner. One build covers the Mac, Linux **and browsers** | ≈ 7 |
| With B | The server is local, so offline matters only for a remote server (the Mac viewing gpu-laptop); same ≈ 7 | ≈ 7 |

Privacy: cached transcripts are meeting content on disk. Keep them in the user's own app/WebKit data dir, clear them
on sign-out or server change, and say so in the UI.

## 5. What the owner sees, keeps and loses

| | Native | Web view (2b / Tauri) |
|---|---|---|
| Look | Real Mac/libadwaita controls (approved p12d) | **The web console in a native frame**: same pages, words and layout as the browser, its own window and Dock icon, no browser chrome. On Linux, Tauri is a GTK 3 frame, not libadwaita |
| Features on day one | MVP slices; the rest "Open in the web console ↗" for months | **Everything the web has**: Notes, admin, API docs |
| Future features | Built 3× (≈ 2.7 W) | Free (≈ 1.05–1.1 W) |
| Recording | Native recorder + call capture | Mic via `getUserMedia` (Info.plist string; on Linux the app must answer WebKitGTK's permission request or it is silently refused). **Call audio stays in Whisper Dictate**, because browser `getDisplayMedia` in WKWebView is not reliable |
| SSE change feed | Swift client | Unchanged `EventSource` (over the pinned connection: 2b via the challenge delegate, Tauri via the proxy) |
| Arabic RTL | Rebuilt per toolkit | Same as the web (WebKit is already a target through iOS Safari); WebKitGTK fonts on KDE to check |
| Lost | — | The approved native p12d look (01, 03, 04, 05, 08) and the S4 History table |
| Same | Server, API, web console for browsers, Whisper Dictate, the GTK 4 mini app, workers, HA | Same |

## 6. Recommendation

| Option | Remaining agent-days | Calendar (3–4 agents) | Per future feature | Verdict |
|---|---|---|---|---|
| 1 Native (current) | ≈ 187 (Mac full ≈ 110) | ≈ 13–15 wks | ≈ 2.7 W | Best look, highest cost forever |
| **2b Web view in Whisper Dictate + GTK 4 app** | **≈ 38** (35 w/o Linux window) | **≈ 3–4 wks** | **≈ 1.05 W** | **Recommended** |
| 2 Tauri, server separate | ≈ 49 | ≈ 4–5 wks | ≈ 1.1 W | Same result as 2b plus a third app, Rust on the host and a pin proxy |
| 3 Tauri + server sidecar (B) | ≈ 80 (Mac only) | ≈ 7–8 wks | ≈ 1.1 W + packaging | Laptop stays Docker anyway, so there are two server builds |
| + A app starts the container | +3 | +½ wk | — | Recommended way to "not depend on a separately run server" |
| + D offline cache | +7 (web view) / +13 (native) | +1–2 wks | — | Later |

## 7. Sources and what could not be confirmed

Checked 18 Nov 2026:
- Sidecar / `externalBin`, target-triple names, PyInstaller named as the Python route: <https://v2.tauri.app/develop/sidecar/>
- WebKitGTK **4.1** on Linux, macOS ≥ 10.15: <https://v2.tauri.app/start/prerequisites/>
- Updater: signing cannot be disabled; Linux = AppImage, Mac = `.app.tar.gz`: <https://v2.tauri.app/plugin/updater/>
- Deep links: config-registered on the Mac (app in `/Applications`); Linux delivers them as a CLI argument and a moved AppImage breaks them: <https://v2.tauri.app/plugin/deep-linking/>
- Single instance: DBus on Linux; snap/flatpak need extra manifest entries: <https://v2.tauri.app/plugin/single-instance/>
- Stronghold: its own vault file (`vault.hold`), not the OS keychain; no deprecation notice on the page: <https://v2.tauri.app/plugin/stronghold/>
- Keychain / Secret Service: community `tauri-plugin-keyring` <https://github.com/HuakunShen/tauri-plugin-keyring>, `tauri-plugin-keyring-store` <https://docs.rs/tauri-plugin-keyring-store>, or the `keyring` crate <https://docs.rs/crate/keyring/>
- Mic in web views: WebKitGTK silently refuses an unhandled permission request <https://github.com/block/buzz/pull/3557>; wry unified permission handler PR <https://github.com/tauri-apps/wry/pull/1654>; macOS 14 prompt regression <https://github.com/tauri-apps/wry/issues/1195>
- WKWebView `getDisplayMedia` broken once the media-capture delegate is implemented (2024): <https://bugs.webkit.org/show_bug.cgi?id=274896>
- WKWebView self-signed / auth-challenge reports: <https://developer.apple.com/forums/thread/15610>

**Not confirmed:**
- Whether wry/Tauri v2 exposes a server-trust or Basic-auth challenge hook. If it does, the Tauri proxy (≈ 4 of the 6 connection days) could go.
- Whether wry PR 1654 is merged in the current Tauri release.
- Whether the WebKit `getDisplayMedia` bug is fixed.
- Whether the laptop's distro ships WebKitGTK 6.0.
- Whether the Stronghold plugin is planned for removal in Tauri v3 (no notice found).
- Whether Tauri's drag-drop default blocks HTML5 file drop on the Mac and Linux.
- The PyInstaller bundle size, which is an estimate.

The S1-style spikes in each option settle these.

## 8. Owner questions

1. **P12 direction.** Native costs about 187 more days and roughly triples every future feature. A web view gives
   the whole console now, but with the web look.
   - A · keep the native plan.
   - **B (recommended)** · web view inside Whisper Dictate and the GTK 4 app (≈ 38 days).
   - C · a new Tauri app (≈ 49 days, Rust on the Mac host, a third app).
   Why B: same result as Tauri for less, no new toolchain, and S4's window and connecting states are kept.
2. **Not depending on a separately run server.**
   - **A (recommended)** · the app starts the local server container when it is down (≈ 3 days).
   - B · pack the server inside the app, Mac only (≈ +31 days, two server builds).
   - C · leave it as today.
   Why A: covers the need for about a tenth of B's cost and keeps the Docker-only rule; the laptop needs Docker anyway.
3. **Offline cache (read-only History + opened transcripts).**
   - A · now (≈ 7 days).
   - **B (recommended)** · later, after the window ships.
   - C · never.
   Why B: with A in question 2 the local server is always up; offline matters only when viewing gpu-laptop remotely.
4. **Linux console window.**
   - **A (recommended)** · L1 sign-in in the GTK 4 app only; the laptop uses the console in the browser.
   - B · also a WebKitGTK console window in the GTK 4 app (+3 days, LAPTOP REQUIRED).
   Why A: the laptop app mainly serves Home Assistant; the browser already gives the same page.

---
Skipped / not checked: nothing was run or spiked; effort figures are estimates from the native plan and line
counts (±30–50 %). Risk: options 2b/2/3 drop the owner-approved native p12d look. That reverses Q1, so it needs the
owner's explicit yes.
