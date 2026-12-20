# Send to Whisper (iPhone share)

> **Purpose:** Set up an iPhone Shortcut that uploads audio or video to the console from the share sheet. · **Audience:** users · **Status:** current

Share an audio or video file from any iPhone app and it becomes a normal transcription job.

## Before you start

- The shortcut uses plain HTTP on the home network. HTTPS would need the root certificate from `scripts/tls.sh`, which the shortcut does not support yet.
- On first run iOS may ask "Allow Send to Whisper to connect to 192.168.1.50?". Tap **Always Allow**.

## Get the setup code

In the console open **System → Storage & access → API keys → iPhone share → Copy setup code**. This creates an upload-only key (it opens `POST /api/jobs` and nothing else) and copies `address|key`, for example:

```text
http://192.168.1.50:8010|wak_ab12cd34_EXAMPLEexampleEXAMPLEexampleEXAMPLEexa
```

Send the text to the iPhone (Notes, AirDrop). Revoke the key in the API keys card to disable the shortcut.

## Build the shortcut

In the Shortcuts app, create a shortcut named "Send to Whisper":

1. In the shortcut details (i), turn on **Show in Share Sheet**. Share Sheet types: **Audio** and **Media** (also Files).
2. **Text:** paste the setup code. To let each person paste their own, use an Import Question on this action.
3. **Split Text:** split the Text by **Custom**, separator `|`.
4. **Get Item from List:** First Item. Rename the variable `address`.
5. **Get Item from List:** Last Item. Rename it `key`.
6. **Get Contents of URL:**
   - URL: `address/api/jobs`, method **POST**.
   - Header `Authorization` = `Bearer ` followed by `key`.
   - Request body **Form**: a field of type **File** named `file`, value **Shortcut Input**.
   - Optional: a Text field `language` with `ar` or `en` (omit for auto-detect).
7. **Get Dictionary Value** `id` from *Contents of URL*, then **If** it **has any value**:
   - **Show Notification:** `Sent: ` + *Name* of Shortcut Input.
   - **Otherwise:** **Show Notification:** `Not sent: ` + *Contents of URL*.
   - **End If**.
8. Optional: **Share → Copy iCloud Link** and set it as `IPHONE_SHORTCUT_URL` in the console (currently a placeholder in `web/src/components/ApiKeys.tsx`), so **iPhone share** opens it.

## Responses

| Response | Meaning |
|---|---|
| `201` with the job JSON (`id`, `status: "queued"`, `filename`, …) | Uploaded |
| `{"error": …}` without `id` | Rejected |
| `401` | Bad or revoked key. "Pair again" means create a new setup code in the console. |
| `422 upload_key_fields` | The request sent a field other than `file`, `language` and `task`, or a `source` other than `upload` |

Repeated `401`s count toward the per-address lockout; wait it out, then retry.
