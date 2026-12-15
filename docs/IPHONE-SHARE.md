# Send to Whisper (iPhone share)

Share an audio or video file from any iPhone app to the console. It becomes a normal job.

Plain `http` on the home network only, for now (HTTPS needs the root certificate from `scripts/tls.sh`, later). The first run may ask "Allow Send to Whisper to connect to 192.168.1.50?": tap **Always Allow**.

## Get the setup code
Console, System, API keys, **iPhone share**, **Copy setup code**. It makes an upload-only key (it opens `POST /api/jobs` and nothing else) and copies `address|key`, for example:

    http://192.168.1.50:8010|wak_ab12cd34_EXAMPLEexampleEXAMPLEexampleEXAMPLEexa

Send that text to the iPhone (Notes, AirDrop). Revoke the key in the API keys card to cut the shortcut off.

## Build the shortcut (Shortcuts app, new shortcut "Send to Whisper")
1. Shortcut details (i): turn on **Show in Share Sheet**; Share Sheet Types: **Audio** and **Media** (also Files).
2. **Text**: paste the setup code. (Or use an Import Question on this action so each person pastes their own.)
3. **Split Text** (the Text above) by **Custom**, separator `|`.
4. **Get Item from List**: First Item. Rename the variable `address`.
5. **Get Item from List**: Last Item (the second). Rename it `key`.
6. **Get Contents of URL**: URL `address/api/jobs`. Method **POST**. Headers: `Authorization` = `Bearer ` then `key`. Request Body **Form**: add field, type **File**, name `file`, value **Shortcut Input**. Optional: add `language` (Text: `ar`, `en` or leave out for auto).
7. **Get Dictionary Value** `id` from *Contents of URL*, then **If** it **has any value**:
   - **Show Notification**: `Sent: ` + *Name* of Shortcut Input.
   - **Otherwise**: **Show Notification**: `Not sent: ` + *Contents of URL*.
   - **End If**.
8. Share (top right) -> **Copy iCloud Link**, then send the link to the developer: it is put in the console (`IPHONE_SHORTCUT_URL`, a placeholder in `web/src/components/ApiKeys.tsx` for now) so **iPhone share** opens it.

A successful upload returns `201` with the job as JSON (`id`, `status: "queued"`, `filename`, ...). A rejection is `{"error": ...}` (no `id`), a bad or revoked key is `401`.

Notes: an `upload` key sends only `file`, `language` and `task` (any other field, or `source` other than `upload`, is `422 upload_key_fields`). A mis-set shortcut's `401`s count toward the per-address lockout (wait it out, then retry). The `401` text for a revoked key reads "pair again": it means set the shortcut up again in the console (new key, new setup code).
