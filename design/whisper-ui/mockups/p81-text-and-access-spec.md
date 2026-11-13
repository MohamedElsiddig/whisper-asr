# #81 — System → Text & documents vs Storage & access (proposed, 13 Nov)

Owner: "I did not even know which is which" (Text model vs Documents); check whether anything belongs in Storage & access.

## What each card really controls (from the code)

| Tile today | Card title today | What it is |
|---|---|---|
| Text model | Text model | Which model does clean-up, translation, edit by voice, the assistant, summaries, thinking levels, speaker-name suggestions. Its **Cloud** option uses a row from the keys list below. LM Studio token lives here. |
| Tone per app | Tone per app | Dictation clean-up tone per app. |
| **Documents** | **Document generation** | **The cloud provider keys list** (Claude, OpenAI, OpenCode Zen/Go, custom). Shared: the Text model's Cloud option **and** Generate documents (the "Default" radio = which one writes documents). |
| Prompts | Document prompts | Requirements / Translation prompts for Generate documents. |
| API keys (Storage & access) | API keys | The opposite direction: keys **other apps** use to call this app (/v1, MCP, LM proxy). |

Root cause: the shared keys list is named after only one of its two users ("Documents"), and the hints point at places that don't exist ("System → Wording", "System → Providers").

## Option A (recommended) — rename in place, own group

Text & documents tiles (desktop groups): **Wording**: Text model · Tone per app — **Cloud**: Cloud AI — **Documents**: Prompts.
- Tile "Documents" → **Cloud AI** (chip "2 keyed" → "2 keys"); card "Document generation" → **Cloud AI providers**, note "API keys for Claude, OpenAI and others · used by the Text model (Cloud) and Generate documents".
- Radio "Default" → **For docs** (title "This provider writes meeting documents").
- Footer: "…Text goes to a provider only when you press Generate documents, or when the Text model is set to Cloud." (today's text is wrong when the Text model is on Cloud).
- Text model note: "clean-up · translation · edit by voice · assistant · summaries · speaker names".
- Storage & access: unchanged. "API keys" keeps its name; the clash goes away because the other card no longer says "keys" in its title.
- Routes: none change (section id stays `documents`).

## Option B — move the keys to Storage & access

Same renames as A, plus: the **Cloud AI** tile moves to Storage & access after API keys (5 tiles); Text & documents keeps Wording (Text model, Tone per app) + Documents (Prompts). The two key cards get one-liners: API keys "keys other apps use to call this app · 4 active", Cloud AI providers "keys this app uses for Claude, OpenAI and others · …".
- Routes: `?tab=text&sec=documents` must follow the section (today "tab wins" → would open Text model); aliases `?tab=docs` and `?providers` → `storage/documents`; the server's assistant action path → `/#/system?tab=storage&sec=documents`.
- Cost: the Text model's Cloud option and the documents radio live on another tab from what they steer; Storage & access grows to 5 tiles (6 with the approved Notes tile, 79-12).

Not proposed: a 6th tab "AI providers" — one card would not fill a tab and the phone picker grows.

## Why "Cloud AI" and not "Cloud providers"
"Cloud providers" / "Document prompts" are cut off on the 390 px phone tile ("Cloud provid…"); "Cloud AI" fits like "Documents" did. The card title keeps the long form.

## States
Unchanged: loading skeleton, "Couldn't load" strip, no-key note on the Text model (now "Open Cloud AI"). Long content: the Text model note wraps to 2 lines on a phone (captured).

## Accessibility
No new controls. Group labels stay desktop-only, as today. Tile titles remain the buttons' names; crumb follows the new titles.

## Strings and routes that change (both options unless marked)

Web:
- `lib/systemSections.ts` — tile title `documents`: "Documents" → "Cloud AI"; group label (A) "Documents" → split "Cloud" [documents] + "Documents" [prompts]; (B) move `documents` to the storage tab, alias/sec-follow rule.
- `pages/System.tsx` — tile chip `${n} keyed` → `${n} key(s)`.
- `ProvidersCard.tsx` — h2, note, footer, radio label "Default" → "For docs" + title.
- `TextModel.tsx` — note; "Open Providers" → "Open Cloud AI" (href `#/system?tab=docs` stays; alias still resolves); fallback reason text.
- `TextModelPick.tsx` — "add a key in System → Providers" ×2 → "System → Cloud AI".
- `DictationCard.tsx`, `LmProxy.tsx` ×2 — "Open Wording" → "Open Text model"; LmProxy "System → Wording uses another source now." → "The Text model uses another source now."; "…settings from System → Wording", "Token: from System → Wording" → "System → Text model".
- `lib/lmproxy.ts` — "(the port in System → Wording)" → "System → Text model".
- `lib/dictations.ts` — "System → Wording → Text model" → "System → Text model".
- `pages/CleanupPage.tsx` — "System → Wording" ×2 (incl. button "Open System → Wording" → "Open Text model").
- `ExportBar.tsx` "Manage providers…" — keep (still true).

Server (`app/src/whisper_app/`), user-facing messages only:
- `text_models.py` NO_PROVIDER, BUILTIN_DOWNLOAD_FIRST, the two "Cloud clean-up is off (turn it on in System → Wording)", the LM Studio token hint.
- `providers.py` ×3 "System → Providers" → "System → Cloud AI"; `assistant_text.py` no_model / no_provider; `assistant.py` action label "Open Providers" → "Open Cloud AI" (path unchanged in A; B → `tab=storage&sec=documents`).
- `cleanup.py` ×2, `services.py` 1162, `lmstudio.py` TOKEN_NEEDED, `lm_proxy.py` ×2, `gpu_share.py` ×2: "System → Wording" → "System → Text model".
- `translate.py`, `dictation_cleanup.py` NO_MODEL_MESSAGE "Settings → Wording" → "System → Text model" — **the Mac app's tests and `dictate/testdata/cleanup.json` assert this exact text**; change together or keep it.
- Docstrings mentioning Wording/Providers: optional, not user-facing.

Tests asserting these strings (to update with the build): web `providers`, `textmodel*`, `system-*`, `lm-proxy`, `cleanup*`, `dictation-card-mac`, `assistant-*`, `docs`, `toolbar`; app `test_text_models`, `test_documents`, `test_lm_proxy_api`, `test_lmstudio_token`, `test_assistant_api`, `test_cleanup_runs`.

## Files
- `changes/81-text-docs.js` — the injected change (A/B), source of truth for the build.
- `tools/p81-review.cjs` — captures; `review-out/p81/p81-{nav,keys,storage,nokey}-{desktop,phone}-{light,dark}.png`.
