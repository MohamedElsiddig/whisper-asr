# Owner setup — Microsoft Entra app + Google Cloud project (P12 sign-in)

> **Purpose:** Steps to register the Microsoft Entra and Google Cloud apps for calendar sign-in. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

For the owner. About 15 minutes per provider. Needed before **P12 S8** (first real sign-in from the Mac app) and
**L1** (the laptop's Linux app); see `docs/plans/P12-DESKTOP-PLAN.md` §5. Calendar links (ICS) and Apple Calendar need none
of it.

**How sign-in works now (owner answers 18 Nov):** you sign in **from the desktop app only** (Whisper Dictate on the
Mac, the GTK app on the laptop). It opens your normal browser; after you approve, the browser returns to the app by
itself (a one-time `localhost` address, authorization code + PKCE). No codes to type, no address to paste, no client
secret for Microsoft. Each account is kept **on this device** (default: the Mac Keychain / Linux Secret Service, the
app syncs) or **on the server** (you choose per account).

What the app does with it: read your **primary calendar** (title, times, attendees, meeting link) and, **only when you
ask**, a Teams/Meet meeting's attendance, transcript and recording. **Read-only.** It never writes, posts, joins or
invites. One registration on each side serves both machines; each machine signs in separately.

> Never paste client ids, tenant ids or secrets into chat, a commit, an issue or a screenshot. See section 3.

---

## 1. Microsoft — one Entra app registration

1. Open <https://entra.microsoft.com> with your work account (Global Administrator, or Application Developer plus
   someone who can grant admin consent). Several tenants: pick the work tenant with the **Settings** (gear) icon.
2. **Entra ID → App registrations → New registration.**
   - **Name:** `Whisper ASR (read-only calendar)` (shown on the sign-in page).
   - **Supported account types:** **Accounts in any organizational directory and personal Microsoft accounts**
     (sign-in authority `common`: your work account and outlook.com / hotmail accounts).
   - **Redirect URI:** platform **Public client/native (mobile & desktop)**, value `http://localhost` (Entra ignores
     the port for `localhost`, so the app's random port works).
   - **Register.** Leave **Authentication → Allow public client flows** = **No** (that switch is only for device code; S8 confirms — if sign-in fails with `AADSTS7000218`, switch it on).
3. **Certificates & secrets:** create **nothing**. The desktop app is a public client with PKCE.
4. On **Overview**, note the **Application (client) ID**.
5. **API permissions → Add a permission → Microsoft Graph → Delegated permissions**, add exactly these (`User.Read` is
   already there):

   | Permission | Why | Admin consent | Accounts |
   |---|---|---|---|
   | `User.Read` | Your name/email: mark you as "Me" and label the account | No | work + personal |
   | `Calendars.Read` | Events of your primary calendar | No | work + personal |
   | `offline_access` (under *OpenId permissions*) | Refresh token, so the 15-minute sync keeps working | No | work + personal |
   | `OnlineMeetings.Read` | Find the Teams meeting behind an event | No | work only |
   | `OnlineMeetingArtifact.Read.All` | Attendance (who joined, how long) | **Yes** (to be confirmed; granting is harmless) | work only |
   | `OnlineMeetingTranscript.Read.All` | The Teams transcript, for real speaker names | **Yes** | work only |
   | `OnlineMeetingRecording.Read.All` | Import the recording, only when you ask | **Yes** | work only |

   Nothing else: no `*.ReadWrite`, no **Application** permissions. Don't want recordings ever? Skip
   `OnlineMeetingRecording.Read.All`; the app then shows the recording option as unavailable.
6. **Grant admin consent for <tenant>** → **Yes**, and check every row says *Granted*. Up to three Teams permissions need it;
   granting all at once means no consent prompt for your work account.

What the app asks for: sign-in requests only `User.Read Calendars.Read offline_access` (works for work and personal
accounts). The four Teams permissions are asked the **first time you import** from a Teams meeting (incremental
consent, work account only); after step 6 that is silent.

Limits (Microsoft): **personal accounts are calendar only**, Teams imports work with the work account. Teams
attendance/transcript/recording exist only for meetings **you organised** with transcription/recording on, a few
minutes after the meeting ends.

**Bring back (to `.env`, not chat):** Application (client) ID. Tenant = `common`. **No secret.**

## 2. Google — one External project, in production without verification

1. Open <https://console.cloud.google.com> (with your Workspace account, so the project sits in your organisation).
   **Create a project**, e.g. `whisper-asr`.
2. **APIs & Services → Library**, enable **Google Calendar API**, **Google Meet REST API**, **Google Drive API**.
3. **Google Auth Platform → Branding:** app name `Whisper ASR (read-only calendar)`, your support and developer
   contact email (`owner@example.com` style; no homepage or privacy policy needed).
4. **Audience → User type: External** (works for Workspace **and** personal Gmail accounts) → **Publish app** → status
   **In production**. Do **not** submit for verification: personal use with fewer than 100 users is exempt.
   (In *Testing* Google expires the sign-in every 7 days; production avoids that.)
5. **Data Access → Add or Remove Scopes** (paste under *Manually add scopes* if not listed):

   | Scope | Why | Class | Accounts |
   |---|---|---|---|
   | `https://www.googleapis.com/auth/calendar.events.readonly` | Events of `calendars/primary` (title, times, attendees, Meet link) | Sensitive | Workspace + personal |
   | `https://www.googleapis.com/auth/meetings.space.readonly` | Meet participants (attendance) and transcript entries | Sensitive | Workspace only |
   | `https://www.googleapis.com/auth/drive.meet.readonly` | Download the Meet recording, only when you ask | Restricted | Workspace only |

   Nothing else (no `openid`/`email`, no write scopes, no `drive.readonly`). The account's email (shown on the
   Calendars card) comes from the `summary` of the primary calendar's event list, which Google sets to the account
   email; S1 confirms it with a calendar-only sign-in, and only if it doesn't hold, the app adds the non-sensitive
   `https://www.googleapis.com/auth/userinfo.email`. Skip `drive.meet.readonly` if you never want recordings: it is
   the only restricted scope.
6. **Clients → Create client → Application type: Desktop app**, name `Whisper ASR` → **Create**. Copy the **Client
   ID** and **Client secret** now (the secret is shown once; rotate it if lost). There is **no redirect URI to
   enter**: Desktop clients accept `http://127.0.0.1:<port>/`.
7. **Workspace accounts:** in the Admin console → **Security → Access and data control → API controls → Manage
   third-party app access → Add app** (by the Client ID) → **Trusted**. Without it Workspace may block an unverified
   app.

At sign-in Google shows **"Google hasn't verified this app"**: click **Advanced → Go to Whisper ASR (unsafe)**, then
approve. This appears at each sign-in; it is expected for an unverified personal-use app.

Limits (Google): **personal Gmail is calendar only** (Meet transcripts/recordings need a Workspace edition that has
them, and you as organiser or co-host). A refresh token **lapses after 6 months unused** (sign in again). **Not yet
confirmed:** whether Google lets an unverified app use the restricted `drive.meet.readonly`; S1 tests it and S8
confirms with your account. If it is refused, recordings import is off and everything else works.

**Bring back (to `.env`, not chat):** Client ID, Client secret.

## 3. Where the values go — on both machines

Not in chat, not in git. On **the Mac and the laptop**, add the same four lines to that machine's server `.env` in the
repo folder (git-ignored), then redeploy the app there (`make redeploy-app`):

```
MS_CLIENT_ID=<client-id>
MS_TENANT=common
GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<client-secret>
```

The desktop app reads them from its own server (password-protected) and keeps nothing in the app bundle. Then sign in
from the desktop app's **Calendars** page on each machine (Mac: Whisper Dictate; laptop: the GTK app) and pick **On
this device** (default) or **On the server**. Tokens are never shown again (only "signed in" and the email).

Removing access: **Disconnect** in the app (deletes the Keychain / Secret Service item or the server row), and revoke at
myapps.microsoft.com / myaccount.google.com → Security → Third-party connections, or delete the registration.

## Sources

- Graph permissions and admin consent: <https://learn.microsoft.com/en-us/graph/permissions-reference>
- Entra redirect URIs (`http://localhost`, port ignored): <https://learn.microsoft.com/en-us/entra/identity-platform/reply-url>
- Google Desktop apps (loopback, PKCE, secret not confidential): <https://developers.google.com/identity/protocols/oauth2/native-app>
- Google unverified apps and the personal-use exemption: <https://support.google.com/cloud/answer/7454865>
