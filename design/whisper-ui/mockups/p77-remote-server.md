# #77 — Whisper Dictate against a remote server (P8.1 item 6) — spec + build checklist

Design only: no `web/`, `app/` or `dictate/` change; nothing built or committed. Plan: `docs/plans/P8.1-PLAN.md` → "Item 6 — plan"
(owner answers 10 Nov, **all recommended**: 1 pairing code first, key fallback, password local/older only · 2 Keychain for
remote servers only · 3 scope `v1` · 4 read-only text model / GPU policy with a key · 5 pin the certificate key (SPKI),
`make tls FORCE=1` keeps it, `ROTATE_KEY=1` changes it · 6 plain-http rules + "Send anyway" · 7 signed zip by hand ·
8 Login Items · 9 manual updates · 10 no auto-fallback, take kept for Retry · 11 key rows + device name on entries ·
12 per-client failure counting behind the proxy first).

Prototype `changes/77-remote-server.js` (console, 77-1..77-5), captures `review-out/p77/` (`tools/p77-review.cjs` console,
`tools/p77-mac.cjs` Mac, sample data `tools/p77-sample.cjs`, probe `tools/p77-probe.cjs`). Console base = the current web
source (#71 layout d + #72–#76) in a `VITE_MOCK=1` Vite in Docker, read-only (non-GET aborted, provider `/models` and `/test`
stubbed); `/api/keys`, `/api/dictate` and `/api/dictations` are served from the sample files. Mac CURRENT = the installed
app's own renders (`--render-ui` 55a menu / 55b pill / 55d first run, `--render-p58` 58a General / Clean up), in
`review-out/p77/src/`. Mac NEW = the same window / pill / menu with only the named part drawn (sidebar icons, status header
and app icon cut from the renders; Inter stands in for SF Pro; colours sampled from the renders). Every address, device name,
key prefix, fingerprint and timing is **[sample]**: `gpu-laptop.local`, `192.168.1.50`, "Studio Mac", `wak_k3x9…`,
`AB12 CD34 …`. #77 is drawn on today's base (#72–#76 built), so each image shows only its own change.

## 1. Who and what

The owner dictates on a second Mac (or this Mac) into the Whisper ASR on another machine (usually the Linux laptop over
`https://gpu-laptop.local:8443`). At a glance he must see: **which server** the app sends to · **is it reachable and am I
signed in** · **is the link encrypted and is it the same server as yesterday**. On the server's console he must see: **which
Macs can dictate here, and how to cut one off**. Secondary: fingerprints in full, test details, why a setting is read-only.

## 2. Changes (one image set each)

| # | Change | Where | Options (rec.) | Effort · impact |
|---|---|---|---|---|
| 77-1 | **Pair a Mac**: code card with code, 10:00 countdown, server address, certificate fingerprint, live status | console · API keys | **A** header button · B tab in New key · C Dictation card row | M · high |
| 77-2 | **Paired key rows**: Mac glyph, "Paired Mac" chip, app version, no Rotate | console · API keys | — | S · medium |
| 77-3 | **Dictation card when this Mac's app sends elsewhere** | console · Dictation | A note + dimmed rows · **B** collapse to one row | S · medium |
| 77-4 | **Device name on Dictation entries** | console · Dictation page | **A** replaces "Mac" in the meta line · B chip | S · medium |
| 77-5 | **HTTPS row with the fingerprint** | console · Access password | — | S · medium |
| 77-6 | **Settings → Server page** (URL, Sign-in, Certificate, Test) | Mac Settings | **A** own page after General · B rebuilt Connection group in General | M · high |
| 77-7 | **Sign-in control** + 7 states | Mac Settings → Server | A segmented · **B** Pair button + "Use a key or password instead" | M · high |
| 77-8 | **Test: one line per check**, first failure ends it | Mac Settings → Server | — | S · high |
| 77-9 | **Certificate prompt** + changed-certificate stop + Certificate row states | Mac | A sheet · **B** own alert window | M · high |
| 77-10 | **Plain http rules** + "Send anyway" for the password | Mac Settings → Server, pill | — | S · medium |
| 77-11 | **First-run Connect step** (before the permissions) | Mac first-run window | — | M · high |
| 77-12 | **Menu + pill states** for a remote that is offline / refuses the key / changed its certificate / is new | Mac menu, pill | — | S · high |
| 77-13 | **Clean up read-only with a key** (text model, GPU sharing) | Mac Settings → Clean up | — | S · medium |

Recommended review order: 77-6 → 77-7 → 77-1 → 77-9 → 77-8 → 77-12 → 77-11 → 77-10 → 77-2 → 77-3 → 77-4 → 77-5 → 77-13
(the Mac Server page sets the words everything else uses; then the pairing pair, then trust, then the edges).

## 3. Console

### 77-1 Pair a Mac (A recommended)

| | **A · button in the API keys header** | B · a tab inside New key | C · a row in the Dictation card |
|---|---|---|---|
| Find it | next to Create key, where keys live | only after Create key | only on a Mac/Linux host with the app installed |
| Laptop server (no local Mac app) | yes | yes | **no** — the Dictation card is about the local app |
| Primary actions | Create key stays the plain button; one panel open at a time | the form has two jobs | the card gets a second job |

**Recommendation: A.** Pairing creates a key, so it belongs with the keys; it works on the Linux laptop, which is the usual
server and has no local Mac app; it mirrors #50's "one command, one code" card.

Panel (inline, like today's shown-once key box, `.ak-new` colours): header `🖥 Pair Whisper Dictate on another Mac` ·
`Expires in 9:41` (tabular, ticks every second, not announced) · Cancel. Body: the code `KXPT-7M3Q` (30 px mono, selectable,
`aria-label` spells it), "On the other Mac: Whisper Dictate → Settings → Server → **Pair with a code**. Works once, for 10
minutes." · **Server** `https://gpu-laptop.local:8443` + Copy (`app_url` from `POST /api/dictate/pairings`) · **Certificate**
🔒 `AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B` "the Mac shows the same — compare before you trust it" · **Status** spinner
"Waiting for the Mac…" (polls `GET /api/dictate/pairings/{id}` every 1 s, #50i; also the `api_keys` topic).

States (`p77-1S-*`): waiting · **paired** (green box, "Paired with Studio Mac", the new key row appears in the list, Done) ·
**plain http** (Certificate row amber: "None — plain http. The key travels unencrypted on this network. Run `make tls` for
HTTPS.") · **expired** / **cancelled** (grey box, New code) · **loopback** (409: "Open this page by its network address
first … `http://192.168.1.50:9000` or `https://gpu-laptop.local:8443`") · **full** (409 `too_many_keys`). Leaving the tab or
Cancel sends `DELETE` (idempotent). The code is never shown again after the panel closes.

### 77-2 Paired key rows

A key made by pairing (proposed additive field on `ApiKey`: `paired: {device, client} | null`; the backend already knows
it at creation) shows: a Mac glyph before the name, a neutral `Paired Mac` chip after the scope chip (tooltip "Made by
pairing: the Mac received the key, nobody saw it"), and the app version at the end of the usage line
(`… · Whisper Dictate 0.2.0`). **Rotate is hidden** on these rows (the Mac can't receive a rotated key; to replace it, pair
again and revoke). Edit and Revoke unchanged; the Revoke confirm reads "Revoke 'Whisper Dictate — Studio Mac'? That Mac
stops dictating to this machine at once; pair it again to undo." Plan W3 = (a): no separate "connected apps" list.

### 77-3 Dictation card when this Mac's app sends elsewhere (B recommended)

Trigger: `dictate.json app_url` is not loopback. A: a one-line note under the header + the server-side rows (Clean up,
Dictation history, Live preview, Assistant) dimmed — but dimmed rows still look editable and fail AA on purpose.
**B (recommended):** the shortcut/permission/login rows collapse into one row — Mac glyph · **Sends to gpu-laptop.local**
`● Connected · paired` · "This Mac's Whisper Dictate uses **https://gpu-laptop.local:8443**. Its shortcuts are in the app's
own Settings; its clean-up, history and preview are on gpu-laptop.local." · `Open gpu-laptop.local ↗`. Uninstall and the
footer stay (the app is still installed here). Tile value `Sends to gpu-laptop.local`. Unreachable state: chip
`Can't reach it` (amber) + "Takes made while it is away are kept on this Mac for Retry." Header Open app / Turn off unchanged.

### 77-4 Device on Dictation entries (A recommended)

The meta line already says `Mail · Mac · Dictate · 6.2 s`. **A:** for an entry made with a key, `Mac` becomes
`🖥 Studio Mac` (the `device` column, with "Whisper Dictate — " stripped; tooltip the full key name); entries made with the
password / loopback keep `Mac` / `Linux`. B: a separate chip at the end — one more thing on an already long line. The opened
entry's Steps add "Sent by Whisper Dictate — Studio Mac (paired key)". The Mac/Linux filter is unchanged (no device filter in v1).

### 77-5 HTTPS row (plan W5)

There is no HTTPS help text in the console today, so the fingerprint goes on the Access password card as a new `HTTPS`
row: `● On` · `https://gpu-laptop.local:8443` · 🔒 fingerprint · **Copy fingerprint**, and one line "Paired Macs check this
fingerprint. `make tls FORCE=1` keeps it; `ROTATE_KEY=1` changes it and every Mac must approve it again." Off: "plain http on
the network — run `make tls` on this machine to add HTTPS for paired Macs and phones." Data: `/tls-public/spki_sha256`
(null → Off). Read-only; no button to run `make tls`.

## 4. Mac

Metrics as the renders: Settings 840 pt, sidebar 201 pt, groups 593 pt, row 13.5 / 11.5 pt, fields 240 × 25 pt,
buttons 22 pt (24 pt in windows). Colours: `Theme` (green ok, amber `#B25000`/`#FFB340`, red `#d70015`/`#ff6961`, accent).

### 77-6 Settings → Server (A recommended)

**A:** a new sidebar page **Server** after General (teal server icon). General keeps the status header + Startup only.
**B:** the Connection group in General grows (URL, Sign-in, Certificate, Test) — General becomes 900 pt tall and mixes the
two jobs. A gives the test results room and keeps one job per page. The status header's chip reads
`Connected · gpu-laptop.local · 42 ms`; its `Test…` button opens the Server page and runs Test.

Server page: group **Server** — `Server URL` (field; checked on commit, 77-10) · `Sign-in` (77-7) · `Certificate` (https
only, 77-9). Group **Test** with the `Test` button top-right of its group (`Last test 14:02`) and the check lines (77-8).
Footer: settings file + Show in Finder (as today). Storage: `APP_URL`, `AUTH=keychain`, `TLS_PIN` in `dictate.conf`; the
secret in the login Keychain (`local.whisper-asr.dictate.server`, account = origin).

### 77-7 Sign-in (B recommended)

**B:** `Pair with a Code…` is the one primary button; "Use a key or password instead" is a link under it (A's segmented
control puts three equal choices first although pairing is the recommended path). States: 1 not signed in · 2 typing the
code (field 120 pt, `XXXX-XXXX`, auto upper-case, Pair default) · 3 pairing… (spinner, then the certificate prompt) ·
4 paired (`Studio Mac  wak_k3x9…  Unpair`) · 5 wrong/expired/used code (red line) · 6 key (secure field + "Pair with a code
instead") · 7 password ("for this Mac's own server or older setups. It opens the whole console."). Unpair revokes the key on
the server when reachable, then deletes the Keychain item.

### 77-8 Test

One line per check, in order reach → secure link → sign-in → server → features. Each line appears as it finishes. The
first failure ends the run, gets the fix sentence, and later checks show `–` grey. Texts are the plan's §2.1 table. The
features line is informational (ⓘ), never a failure. A 401 stops background polling (plan §2.1 401 handling).

### 77-9 Certificate (B recommended)

**B:** its own alert-style window (centred, floating), because the trigger is often a take with Settings closed; A (a
sheet) only works while Settings is open. First contact: app icon · "First connection to gpu-laptop.local" · where to compare
(pairing card / Access password → HTTPS) · fingerprint in 2 × 4 groups (mono) · Issued to / Valid until · Cancel ·
**Trust This Server** (default). Changed: app icon with a red badge · "The certificate of gpu-laptop.local changed" ·
"Nothing was sent … can also mean another machine is pretending to be it" · Pinned vs Now (red) · **Keep Blocked**
(default) · Trust the New Certificate… (red text) → a second confirm (Cancel default). Settings → Server → Certificate row:
not trusted yet (amber, Review…) · pinned (green, Forget) · changed (red, Review…) · trusted CA (no pin).

### 77-10 Plain http

`http://<IP | .local | bare name>`: amber line under the URL ("Not encrypted — someone on this network could read your
dictations and the key."). `http://<real domain>`: red line on commit, value not saved ("Use https:// for a domain name
(macOS blocks plain http)."). Loopback: nothing. Password over plain http to a non-loopback host: Test stops at sign-in
with "This sends the console password unencrypted." + **Pair Instead** (primary) / Send Anyway (remembered per origin,
`ALLOW_PLAIN_PASSWORD`); the first take shows the pill `Password not sent · the link isn't encrypted · audio kept
[Open]`.

### 77-11 First run

When there is no `dictate.conf`, the first-run window (same 620 pt layout as #55d) starts with **Connect to Whisper ASR ·
Step 1 of 2**: Server (field) · Pairing code (field + Pair) · links "Use a key or password instead" and "Whisper ASR runs on
this Mac" (fills `http://127.0.0.1:9000`) · status line bottom-left · Later / **Continue** (enabled once Test passes). States:
fresh · pairing… · certificate prompt on top · paired → Continue · plain http amber. Step 2 is today's permissions window
with "Step 2 of 2" in its lead line; then Launch at login (Login Items, on). A local install made by the console helper
skips Step 1 (it already has a conf). "Move to Applications" is offered by a standard alert when run from Downloads (not drawn).

### 77-12 Menu + pill

Menu status block (first item): Idle remote adds a second line `🔒 gpu-laptop.local · 42 ms`; `Open Whisper ASR` becomes
`Open Whisper ASR on gpu-laptop.local`. New states — **remote offline** (red dot, "Can't reach gpu-laptop.local · Is it awake
and on this network? Your takes are kept.", Try Again, Retry Last Take kept) · **sign-in refused** (amber, "Pair Again…" →
Settings → Server) · **certificate changed** (red ⊘, "Review Certificate…" → the 77-9 window; Start disabled) · **approve
the certificate** (amber). Menu-bar icon: today's error badge for changed/offline, amber badge for refused/approve; no new
shapes. Pills (300 × 56, error title, 8 s drain): `Can't reach gpu-laptop.local · audio kept — Retry when it's back [Retry]`
· `Sign-in refused · pair again in Settings → Server [Open]` · `Certificate changed · nothing was sent · audio kept [Review]`
· `Approve the server · first connection — check its certificate [Review]` (neutral title).

### 77-13 Clean up with a key

When `auth.can_change_settings` is false: the Text model group header gets `🔒 Set in the console`; Text model and GPU
sharing show their values as plain secondary text (no pop-up, no segmented control, the model list isn't fetched); one
footer row "Read-only: this Mac signs in with a key. Change them in the console." + `Open console ↗`. With the password,
loopback or an open server: today's controls.

## 5. Accessibility

Code and fingerprint have spelled-out `aria-label`s; the countdown is not a live region (the status line is, polite). Status
words are never colour only (✓ ✕ ⚠ – glyphs + words; dimmed rows in 77-3 A are the reason B is recommended). Phone: every
button in the new console parts ≥ 44 px (CSS in the prototype); no horizontal overflow at 390 px (measured, 0 px). Mac: the
alert's default button is the safe one in the changed state (Keep Blocked); VoiceOver reads each Test line as it appears.

## 6. Implementation checklist

**Web (S4, frontend-dev):**
1. `api/types.ts`: `ApiKey.paired?: {device: string; client: string} | null`; `DictatePairing`, `DictatePairingStatus`;
   `DictationEntry.device?: string | null`; `TlsInfo {url, short, names, not_after} | null`.
2. `ApiKeys.tsx`: `Pair a Mac` button (`btn sm`, Mac icon, before Create key; disabled when full); `PairPanel` (one panel
   at a time with the create form / shown-once key), 1 s poll + `api_keys` topic, `DELETE` on Cancel/unmount/tab leave;
   states as 77-1S; paired rows (glyph, chip, version, no Rotate, Revoke text).
3. `DictationCard.tsx`: remote mode when `app_url` isn't loopback → collapsed row (77-3 B), tile value, unreachable chip.
4. `DictationEntry.tsx`: meta `device` replaces the client word (77-4 A) + Steps line.
5. `StorageCards.tsx` `AccessPasswordCard`: `HTTPS` row (77-5) with Copy fingerprint.
6. Tests (vitest in `node:22.23.4`): panel states from mocked routes; countdown; Cancel sends DELETE; paired row has no
   Rotate; remote card; device word; HTTPS on/off; 390 px no overflow; the code never in `localStorage`.

**Mac (S5, backend-dev Swift):**
1. `SettingsModel` page `.server` after `.general`; Server page view (URL, Sign-in, Certificate, Test); General loses
   Connection; the status chip text `Connected · <host> · <ms> ms` when not loopback.
2. Sign-in states (77-7 B), pairing call `POST /v1/dictate/pair`, Keychain store, Unpair.
3. `TestRunner` with the 5 ordered checks and texts (77-8), first failure stops.
4. `CertificatePrompt` window (77-9 B) + changed-cert window + second confirm; Certificate row states.
5. URL policy (`server_url_policy.json` vectors) → amber / refuse; password-over-http stop + Send Anyway.
6. First-run Connect step before `PermissionsWindowView` ("Step 2 of 2").
7. `MenuContent` status block states + `Open Whisper ASR on <host>`; `PillModel` new error cases; menu-bar badge mapping.
8. Clean up read-only when `can_change_settings == false`.
9. Re-render with a `--render-p77` mode (each state above, light/dark, 2×) for the post-build check; `PillContentTests`
   strings fit 300 pt.

## 7. Re-running the captures

```sh
docker run -d --name p77-mockvite -p 127.0.0.1:5177:5174 -v "$PWD/web:/web:ro" -v p77-web-nm:/web/node_modules -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p77-mockvite)
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p77-review.cjs            # ONLY=1,2 · THEME=light
A="$HOME/Applications/Whisper Dictate.app/Contents/MacOS/WhisperDictate"
"$A" --render-ui <dir>; "$A" --render-p58 <dir>   # copy 55a-menu-*, 55b-pill-*, 55d-permissions-1-fresh-*, 58a-full-general-*, 58a-full-cleanup-* to review-out/p77/src/
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p77-mac.cjs               # ONLY=6,7 · THEME=dark
docker rm -f p77-mockvite && docker volume rm p77-web-nm
```
