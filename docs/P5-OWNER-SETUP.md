# P5 owner setup — Microsoft Entra app + Google Cloud project

For the owner. About 15 minutes per provider. You need this before stages **S8** (Microsoft 365 + Teams) and
**S9** (Google Calendar + Meet) of `docs/P5-MEETINGS-PLAN.md` can be tested. Stages C1 (calendar link) and C2 (Apple
Calendar) need none of it.

What the app will do with this: read your **primary calendar** (title, times, attendees, meeting link) and, for
meetings you organised, read the platform's attendance, transcript and recording. **Read-only.** It never writes,
posts, joins or invites anything. One registration on each side serves both machines (the Mac app on
`http://localhost:9000` and the laptop app on `http://app.local:9000` / `http://192.168.1.50:9000`); each machine
signs in separately.

> Never paste client ids, tenant ids or secrets into chat, a commit, an issue or a screenshot. See step 3.

---

## 1. Microsoft 365 — Entra app registration

**App type:** single-tenant **public client** using the **device-code** sign-in (the app shows a short code; you
enter it at microsoft.com/devicelogin from any browser). That is why there is **no redirect URI and no client
secret**.

1. Open <https://entra.microsoft.com> as a Global Administrator (or Application Developer + someone who can grant
   consent). If you have several tenants, switch to the work tenant with the **Settings** (gear) icon.
2. **Entra ID → App registrations → New registration.**
   - **Name:** `Whisper ASR (read-only calendar)` — users see this on the sign-in page.
   - **Supported account types:** **Single tenant only – <your tenant>**.
   - **Redirect URI:** leave empty.
   - **Register.**
3. On **Overview**, note **Application (client) ID** and **Directory (tenant) ID** (both GUIDs).
4. **Authentication** → **Settings** tab (older layout: *Advanced settings*) → **Allow public client flows** =
   **Enabled / Yes** → **Save**. (Device code only works for public clients.)
5. **Certificates & secrets:** do **not** create a secret. A public client cannot hold one.
6. **API permissions → Add a permission → Microsoft Graph → Delegated permissions**, add exactly these (a fresh
   registration already has `User.Read`; keep it):

   | Permission | Why the app needs it | Admin consent required (Microsoft) | Stage |
   |---|---|---|---|
   | `User.Read` | Your name/email, to mark you as "Me" among the attendees and label the account | No | S8 calendar |
   | `Calendars.Read` | Read events of `/me/calendar` (title, times, attendees, Teams link) | No | S8 calendar |
   | `offline_access` | A refresh token so the 15-minute sync keeps working without signing in again (under *OpenId permissions*) | No | S8 calendar |
   | `OnlineMeetings.Read` | Find the Teams meeting behind a calendar event by its join link | No | S8 Teams |
   | `OnlineMeetingArtifact.Read.All` | Attendance reports (who joined, when, how long) | No | S8 Teams |
   | `OnlineMeetingTranscript.Read.All` | The Teams transcript (`.vtt` with speaker names) for real speaker names | **Yes** | S8 Teams |
   | `OnlineMeetingRecording.Read.All` | Import the Teams recording as a job when there is no local recording | **Yes** | S8 Teams |

   Nothing else: no `Calendars.ReadWrite`, no `*.ReadWrite`, no **Application** permissions (those would read every
   user's data without a sign-in). If you never want Teams recordings imported, skip
   `OnlineMeetingRecording.Read.All`; the app will show the recording option as unavailable.
7. **Grant admin consent for <tenant>** → **Yes**. Two of the permissions require it, and granting once for all
   seven means no consent prompt at sign-in and no surprise if user consent is restricted in your tenant. Check that
   **Status** shows *Granted for <tenant>* on every row.

Limits to know (Microsoft, not the app): Teams attendance/transcript/recording are readable only for meetings **you
organised**, only if transcription/recording was turned on in that meeting, and they appear some minutes after the
meeting ends.

**Bring back:** Application (client) ID, Directory (tenant) ID. **No secret.**

## 2. Google — Cloud project for Calendar + Meet

**App type:** OAuth client **Desktop app** with PKCE and a loopback redirect. Google's device-code sign-in does not
allow Calendar scopes, so it cannot be used.

1. Open <https://console.cloud.google.com> signed in with your **Workspace admin** account. **Create a project**
   (e.g. `whisper-asr`) under your Workspace organisation, not "No organisation" — that is what makes *Internal*
   available in step 3.
2. **APIs & Services → Library**, enable: **Google Calendar API**, **Google Meet REST API**, **Google Drive API**.
3. **Google Auth Platform → Branding:** app name `Whisper ASR (read-only calendar)`, your support email, developer
   contact email. **Audience → User type: Internal.**
   - *Internal* = only accounts in your Workspace; no Google verification, no test-user list, and refresh tokens are
     **not** limited to 7 days.
   - Only if the calendar you want is a **personal @gmail.com** account: *Internal* is not available. Use
     **External**, keep **Publishing status: Testing**, and under **Audience → Test users → Add users** add that one
     address. Cost: in Testing, Google expires refresh tokens after **7 days**, so the app will ask you to sign in again
     weekly ("Sign in again" on the Calendars card). Tell us if this is your case (open question 1).
4. **Data Access → Add or Remove Scopes**, add exactly these (paste the URLs under *Manually add scopes* if they are
   not in the list):

   | Scope | Why | Google class | Stage |
   |---|---|---|---|
   | `https://www.googleapis.com/auth/calendar.events.readonly` | Read events (title, times, attendees, Meet link) on `calendars/primary`. Narrower than `calendar.readonly`, which also exposes calendar settings and sharing | Sensitive | S9 calendar |
   | `https://www.googleapis.com/auth/meetings.space.readonly` | Meet conference records: participants (attendance) and transcript entries with speaker names | Sensitive | S9 Meet |
   | `https://www.googleapis.com/auth/drive.meet.readonly` | Download the Meet **recording** file from Drive. Narrower than `drive.readonly` (only files Meet created) | Restricted | S9 Meet |

   Nothing else: no `openid`/`email` (each event already marks you with `self: true`), no write scopes, no
   `drive.readonly`. Skip `drive.meet.readonly` if you never want Meet recordings imported. With *Internal* the
   sensitive/restricted classes need no Google review.
5. **Google Auth Platform → Clients → Create client → Application type: Desktop app**, name `Whisper ASR`,
   **Create**. Leave *AI-powered agent* unticked.
   - **Copy the Client ID and Client secret now** (or download the JSON). Google shows the secret only at creation;
     if lost, use the client's secret rotation to make a new one.
   - There is **no redirect URI to enter**: Desktop clients accept a loopback address
     (`http://127.0.0.1:9000/api/calendars/google/callback` or `http://localhost:9000/…`).
6. Sign-in per machine, for reference:
   - **Mac** (console on `http://localhost:9000`): Google sends you back to the app automatically.
   - **Laptop app opened from another computer** (`http://app.local:9000` or `http://192.168.1.50:9000`): Google
     cannot redirect to a LAN address for a Desktop client, so the return page will fail to load — copy that page's
     address and paste it into the console's *Paste the address* box (approved design 80-9). Opening the console on
     the laptop itself at `http://localhost:9000` avoids the paste.
7. If your Workspace restricts third-party apps (Admin console → Security → API controls), make sure internal apps
   are trusted, otherwise sign-in is blocked.

Limits to know (Google): Meet transcripts/recordings exist only if they were turned on, need a Workspace edition that
has them, and are readable when you were the organiser or co-host. Refresh tokens also lapse after 6 months unused.

**Bring back:** Client ID, Client secret, and whether you chose Internal or External.

## 3. Where the values go

Not in chat, not in git. On **each machine** that should see the calendar (Mac, and the laptop if wanted), add them
to that machine's `.env` in the repo folder (already git-ignored), then redeploy the app (`make redeploy-app`):

```
MS_CLIENT_ID=<Application (client) ID>
MS_TENANT=<Directory (tenant) ID>
GOOGLE_CLIENT_ID=<…apps.googleusercontent.com>
GOOGLE_CLIENT_SECRET=<client secret>
```

Then **System → Connections → Calendars → Sign in** (Microsoft: enter the code; Google: approve) on that machine.
The app stores the resulting tokens in its own database and never shows them again (only "signed in" + a hint).
Removing access later: **Disconnect** in the app, and on the provider side revoke at
myapps.microsoft.com / myaccount.google.com → Security → Third-party connections, or delete the registration.

## Sources (checked 13 Nov 2026)

- Register an app (Entra admin centre steps, account types, client/tenant ids):
  <https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app>
- Device code flow (tenant id in the endpoint, `offline_access` → refresh token):
  <https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code>
- Public clients, when to enable "Allow public client flows", no secrets:
  <https://learn.microsoft.com/en-us/entra/identity-platform/msal-client-applications>
- Graph permission names and "Admin consent required" values:
  <https://learn.microsoft.com/en-us/graph/permissions-reference>
- Google Desktop apps (Desktop app type, loopback, PKCE, secret not confidential, OOB removed):
  <https://developers.google.com/identity/protocols/oauth2/native-app>
- Refresh-token expiry (7 days in Testing, 6 months unused, 100 per client):
  <https://developers.google.com/identity/protocols/oauth2>
- Calendar scopes: <https://developers.google.com/workspace/calendar/api/auth>
- Meet scopes and classes: <https://developers.google.com/workspace/meet/api/guides/authenticate-authorize>
- Meet transcript entries scope:
  <https://developers.google.com/workspace/meet/api/reference/rest/v2/conferenceRecords.transcripts.entries/list>
- Consent screen (Branding, Audience, Data Access, test users):
  <https://developers.google.com/workspace/guides/configure-oauth-consent>
- Desktop client creation (Clients → Create client): <https://developers.google.com/workspace/guides/create-credentials>
- Secret shown only at creation: <https://support.google.com/cloud/answer/15549257>

## Open questions

1. Is the Google calendar a **Workspace** account (Internal, no 7-day limit) or personal **@gmail.com** (External +
   Testing, sign in again weekly)?
2. Should both machines connect calendars, or only the Mac? (Each signed-in machine keeps its own tokens.)
3. Teams/Meet **recordings** import: keep `OnlineMeetingRecording.Read.All` and `drive.meet.readonly`, or drop them
   (attendance + transcript only)? Dropping them removes the only restricted Google scope.
4. The plan (§7.5) puts the ids in `.env`; the brief said "the app's settings". `.env` is the simplest and matches the
   plan; a console form would need new UI (design-review) and secret storage. Keep `.env`?
5. For backend (not the owner): the Google callback is behind the access password; if the console is on `localhost`
   but the redirect is `127.0.0.1`, the session cookie will not match. Use the console's own loopback origin as the
   redirect base.
