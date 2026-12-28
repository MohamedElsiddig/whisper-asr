# Retire Whisper Large-v3 and Parakeet (owner, 28 Dec)

Status: **built 28 Dec (002468a, 0da954c, 64c3b79, 14ba25b).** Author: architect (read-only). Owner decisions 28 Dec:
1. Retire **Whisper Large-v3** everywhere (CUDA worker, app, web, Mac MLX worker, dictation apps, tests, docs, tracker). The Mac then runs **Turbo only** (owner accepted).
2. Retire **Parakeet** (TDT 0.6B v2: onnx on the CUDA worker, parakeet-mlx on the Mac) the same way.
3. Callers that name either model (any alias) **keep working and run Cohere Transcribe 2 instead**, with Cohere's existing fallbacks. Where Cohere can't serve, Turbo answers (or the text model for translation), always with a note. The alias is documented in `docs/API-CONTRACT.md`, so the "never silently swap" rule still holds.

Cohere in use = **Cohere Transcribe 2.0**, q8_0 GGUF (`cstr/cohere-transcribe-2.0-GGUF`, file `cohere-transcribe-2-q8_0.gguf`, 2.2 GB on the live volume), run by the CrispASR child (`worker/cuda/cohere.py`).

Live state, checked read-only on 28 Dec: there are **no** Large-v3 or Parakeet jobs, listeners or settings in the live DB, except `parakeet_fallback_model = "turbo"` (it becomes an orphan and is deleted). Large-v3 is already off the live volume (since 13 Dec). Parakeet takes **3.0 GB** (`models--istupakov--parakeet-tdt-0.6b-v2-onnx`) plus its 6.3 MB VAD (`models--istupakov--silero-vad-onnx`). The migrations below exist for other DBs (the Mac's, older backups).

---

## (b) Behaviour after removal

### Retired names (one table in `app/src/whisper_app/models.py`, case-insensitive)
`RETIRED = ("large-v3", "whisper-large-v3", "mlx-community/whisper-large-v3-mlx", "systran/faster-whisper-large-v3", "parakeet", "parakeet-v2", "parakeet-tdt-0.6b-v2", "istupakov/parakeet-tdt-0.6b-v2-onnx", "mlx-community/parakeet-tdt-0.6b-v2", "nvidia/parakeet-tdt-0.6b-v2")`.
Careful: `large-v3-turbo`, `whisper-large-v3-turbo`, `large-v3-turbo-ar` and the oddadmix repo are **Turbo / Turbo-AR names and stay**. Every grep/sed must exclude `large-v3-turbo*`.

`check_model(v, …)`: a retired name returns `COHERE` when `allow_cohere`, else `DEFAULT_MODEL` (Turbo). A request that named a retired model is stored with **`model_explicit = 0`**. This follows the "Cohere as the default" routing that already exists in `runner.py:584-594`, not the explicit-Cohere routing (explicit Cohere errors instead of falling back). The one-line helper is `retired(v)`, and the callers set `asked = bool(model) and not retired(model)` (`services.py:1069`, `ingest_path` ~1108, `create_link_job`, `retry` 1265/1290).

| Path | Named `large-v3` / `parakeet*` | Runs |
|---|---|---|
| `/v1` + `/openai/v1` `audio/transcriptions` (source `api`) | yes | **Cohere** (implicit). Clip < 4 s (`COHERE_MIN_SEC`) → **Turbo**, note "Too short for Cohere Transcribe 2 — transcribed with large-v3-turbo". Worker without Cohere (Mac, plain server) → **Turbo**, note "Cohere Transcribe 2 isn't available on X — transcribed with large-v3-turbo" (today: Large-v3). Language Auto → Turbo detects, then Cohere (unchanged). Detected language outside Cohere's 14 → **Turbo + note** (new, see D3; explicit Cohere still fails `language_unsupported`). `served_by_note` carries the note. |
| `/v1 audio/translations` | yes | The transcription step is the row above. The English step always uses the **text model** (Translate with = Text model is now the only engine). No text model → 409 `no_text_model`. Text model failing → 502 `text_model_failed` (unchanged rules, owner 13 Dec). |
| Dictation takes (`X-Dictation-*` source), dictation preview, MCP `transcribe` | yes | **Turbo** (these never use Cohere, `job_default`). A dictation app configured with `MODEL=large-v3` keeps working. |
| `whisper-1`, no model, unknown names | — | Unchanged: `job_default(final_model)` = Turbo. |
| `/v1/models` | — | Lists `large-v3-turbo`, `cohere-transcribe-2`, `large-v3-turbo-ar`. Retired names are aliases and are **not listed** (same as `whisper-1`). |
| Console job (upload / record / link), `task=translate` | — | Always transcribe, then text-model translate (`translate_after`). `for_task`, `TRANSLATES`, `TRANSLATE_MODEL`, `translate_missing` and `Services.whisper_translate` are deleted, along with the `audio_translate._backup*` Large-v3 backup. |
| Live session `model=large-v3/parakeet*` | yes | Cohere (`check_model(..., allow_cohere=True)`); on a worker without Cohere → 409 `model_missing` (explicit session pick, no swap). A **settings-default** `live_model = cohere` on a worker without Cohere → Turbo (one new line in `live.py` ~338, which mirrors the runner's implicit rule). The Live "English only" path (`live.py:315-317`) is deleted. |
| Compare (A/B variants) | — | Choices are Turbo / Cohere / Turbo · Arabic dialects. `otherModel`: Turbo/Turbo-AR ↔ Cohere. `defaultCompare`: Cohere when installed and the main transcript isn't Cohere, else Turbo. The English-only greying is deleted. `variants.py:156-167` loses the `for_task` and English-only branches. |
| Final model setting | stored `large-v3` / `parakeet-v2` | Migrated to `cohere` (console jobs on a worker without it fall back to Turbo with a note, as today). `PUT /api/settings` `final_model`/`live_model` accept only `turbo` / `cohere` (`api.py:136-137`). |
| Parakeet fallback setting | `parakeet_fallback_model` | Setting, `api.py:138`, `FALLBACK_MODELS`, `DEFAULT_FALLBACK`, `check_fallback`, `fallback_note`, `unchecked_note` and the whole runner route (`_route_for`, `ChunkRoute`, `_fallback_key`, `_chunk_route`, P(en) windows) are deleted. The DB row is deleted by the migration. |
| Translate with (System → Text & documents) | stored `translate_engine = whisper` | `TRANSLATE_ENGINES = ("text",)` (`text_models.py:61`). The existing read coerces any other value to `text` (`text_models.py:698`), so no migration is needed. A PUT of `whisper` gets 422. The web select is removed. |
| Wyoming / Home Assistant listeners | stored `model=large-v3`, or `engine=parakeet` | Migrated: `engine='whisper'`; model `cohere` if `language` is one of Cohere's 14, else `turbo`; `fallback_model=NULL`. HA itself never names a model (it connects to a port), so it is unaffected. Presets: `assist_en` falls back to **Turbo** (was Large-v3) when the default worker has no Cohere, and so does `assist_ar` when it has no Turbo-AR (`wyoming_listeners.py:928-930`). `TURBO_AR_FALLBACK = "turbo"` (the dialect Turbo not downloaded yet → Turbo answers). The `parakeet` engine is gone (422 `bad_engine`). The #68 one-time "Large-v3 → Turbo-AR" switch (`ar_switch`) only ever matched `model='large-v3'`, so it becomes dead code and is deleted with its route and banner. |
| Dictation Re-transcribe | default was Large-v3 | See **D2**. Recommended: choices Cohere (new default when installed and the take is ≥ 4 s) / Turbo / Turbo-AR, with `allow_cohere=True` in `dictations_rerun.py:151`. |
| CUDA worker direct (`:9000`, e.g. Hermes) | `large-v3`, `parakeet*` | The worker doesn't know them, so its existing unknown-name rule applies: **default Turbo** + `served_by` note "served by large-v3-turbo (requested large-v3)" (`server.py:950-965`). The worker can't do Cohere's detect/short-clip routing; the app does. Hermes sends `whisper-1`, so it is unaffected. `/v1/audio/translations` and `task=translate` → 400 `task_unsupported` for every model (Turbo never really translated). |
| Mac MLX worker | — | Turbo (and Turbo-AR where converted) only. App jobs naming the retired models → Turbo with a note, because the Mac has no Cohere. |
| Old data (finished jobs, variants, dictation entries naming `large-v3` / `parakeet-v2`) | — | **Not migrated.** They record what really ran. Display: the web shows the stored name as-is when `modelKeyOf` returns null (`models.ts` `modelLabel` ~271: `k ? MODELS[k].label : j.model`; `JobCard.tsx:73` likewise). The columns `fallback_reason`, `model_parts` and `vocab_skipped='parakeet_no_prompt'` stay; there are no new writes. Retry / Compare of an old row: `_retry_model` passes its `model_req` through `check_model` → Cohere, implicit. Readers of old notes in `dictations.py:781` and `dictations_rerun.py:254` stay as they are. |
| Queued jobs at deploy time | `model_req` retired | The migration sets `model_req='cohere', model_explicit=0` (queued/running rows only). |

### Migrations (one idempotent block in `Database._migrate`, `db.py:488`, run every boot)
```sql
UPDATE settings SET value='"cohere"' WHERE key IN ('final_model','live_model') AND value IN ('"large-v3"','"parakeet-v2"');
DELETE FROM settings WHERE key='parakeet_fallback_model';
UPDATE wyoming_listeners SET engine='whisper', fallback_model=NULL,
  model=CASE WHEN language IN (<Cohere's 14>) THEN 'cohere' ELSE 'turbo' END
  WHERE type='stt' AND (engine='parakeet' OR model IN ('large-v3','parakeet-v2'));
UPDATE jobs SET model_req='cohere', model_explicit=0 WHERE status IN ('queued','running') AND model_req IN ('large-v3','parakeet-v2');
```
(The listener language list comes from `LANGUAGES[COHERE]`; build the `IN` list from it, never a copy.)

---

## (a) Touch-list (file:line from 28 Dec HEAD `915bac5`)

### App backend (`app/src/whisper_app/`)
- `models.py` (whole file, 269 lines). Delete: `MODELS["large-v3"]` :8, `PARAKEET*` :11-15, `TURBO_AR_FALLBACK` :25 (→ `"turbo"`), `WORKER_IDS/DISPLAY/SIZES/ENGINE/LANGUAGES/PROMPTABLE/TRANSLATES` entries :35-62, `FALLBACK_MODELS`/`DEFAULT_FALLBACK` :50-51, `PARAKEET_MIN_EN_PROB`/`FALLBACK_REASONS`/`VOCAB_SKIPPED_NO_PROMPT` :64-68, `TRANSLATES`/`TRANSLATE_MODEL` :71-72, `turbo_ar_translate_message` (text → "…can't translate; set Translate with to the text model"), `check_model` parakeet branch :111, `for_task` :121-127, `check_fallback`, `fallback_note`, `english_only*`, `unchecked_note`, `_lists_parakeet`, the parakeet branches of `supports`/`worker_id_for`, `translate_note`, `translate_missing`. Add: `RETIRED` + `retired()` + 2 lines in `check_model`. Module docstring :1-4.
- `runner.py`: imports :33-37; Parakeet route dataclasses :71-96; `parakeet_fallback` ctor :108-117; `for_task` + "Cohere unsupported → Large-v3" :578-586 (→ `DEFAULT_MODEL`); route use :597-611, :664-690, :728-810; translate-missing fail :926-927; out-of-14 swap for implicit Cohere :723 (D3); the whole P11 routing block :1009-1311 (`_fallback_key`, `_route_for`, P(en) detection, `_chunk_route`, model_parts / fallback notes). This is the biggest deletion.
- `services.py`: imports :38-41; :59, :176 (parakeet refs); ar-switch / turbo-AR possible :286-351 (the ar-switch part goes); settings seed `parakeet_fallback_model` :598; runtime_settings :666-668, :689; `_parakeet_fallback` :860-864; `check_installed` :897-931 (drop `for_task`, the Large-v3 swap and the Parakeet fallback pre-check; Cohere-not-on-worker implicit → Turbo); cloud checks :939-985 (Parakeet branches); `retired()` → `asked` :1069 / :1108 / :1145 / :1265 / :1290; `translate_engine` branches :1082, :1253 (always `translate_after`); `whisper_translate` :1297-1340 (delete); :1454.
- `openai_api.py`: docstring :1-13; import :25; `MODEL_NAMES` :38 (drop `"large-v3"`, `DISPLAY[PARAKEET]`); comments :140-142; translate refusal :145-150 (drop the `translate_engine=="whisper"` half); Large-v3 pre-check :157-158 (delete); :192, :227 comments.
- `audio_translate.py`: docstring :1-42; `english_guard(whisper=)` :211-228; `translate_audio` :378-381 (the `translate_engine=="whisper"` branch); `_backup_segments` / `_backup` :455-500 (delete). Keep `recover()`: it clears hidden children left by a pre-deploy flow.
- `translate.py` :3, :240 (docstrings). `text_models.py:61` `TRANSLATE_ENGINES = ("text",)`.
- `live.py`: :26-29 docstring, :315-317 (English-only), ~:338 (settings-default Cohere → Turbo when unsupported).
- `utterance.py`: :12-13, :35, :99-124 (fields), :241-323 (Turbo-AR fallback → Turbo text), the Parakeet runner :447-604 (delete).
- `wyoming_server.py`: :44, :61-68 `MODEL_DESCRIPTION`, :81-83, :98, the Parakeet engine :482-566.
- `wyoming_listeners.py`: :41, :55-82 (engines), preset comments :108-111, migrate language :292-294, ar-switch :300-360 (delete), validation :437-476, :533-563 (parakeet engine / fallback), :589, :675, :729, Parakeet state :842-887, presets :917-930 (→ `turbo`), overview `ar_switch` :942. `wyoming_api.py:160-164` (ar-switch route).
- `gpu_share.py`: :224, Parakeet planning :451-501 (delete), :633, :1385 (comment).
- `workers.py`: :90, :124 (comments), `_engine_label` parakeet :343-358.
- `variants.py`: :27 import, :123, :156-167.
- `api.py`: :45 enum → `["turbo","cohere","turbo-ar"]`; :135-138; :592 (`parakeet_fallback_model` key).
- `mcp_tools.py`: :27 (Mac text), :117-118, :224-231 (`Literal["turbo"]` + description).
- `jobs.py` :100, :162, :348-353 and `db.py` :226, :378-391: comments only, columns stay. `db.py:_migrate` gets the block above.
- `health.py:266`, `worker_client.py:195, :763`, `lm_proxy.py:707`, `host.py:1029`, `cloud_stt.py:55-57` (see D1): comments / no change.
- `dictations_rerun.py:151` (D2). `worker_setup.py:578` + `app/Dockerfile:86`: drop `worker/parakeet-requirements.txt` from the Mac bundle.
- Tests to **delete**: `test_parakeet_routing.py`, `test_wyoming_parakeet.py`, `test_translate_with.py` (rewrite as 2 tests: `whisper` → 422, stored `whisper` reads `text`), `test_translate_model.py` (keep only the text-first cases not already in `test_qa_translate_text_first.py`). To **edit**: `test_models.py`, `test_workers.py`, `test_cohere_jobs.py`, `test_p68_turbo_ar*.py`, `test_p68_mac.py`, `test_gpu_share*.py`, `test_cloud_*`, `test_translate_*`, `test_qa_translate_text_first.py`, `test_translations.py`, `test_dictation*`, `test_wyoming_*`, `test_health.py`, `test_bug_batch.py`, `test_cleanup_runs.py`, `conftest.py` (FakeWorker model list) and ~30 one-line files (run `git grep -n -E "large-v3([^-]|$)|parakeet" app/tests`).

### Web (`web/src/`)
- `lib/models.ts`: header :1-4; `ModelMeta` comments; `PARAKEET`/`PARAKEET_ID` :31-33; `MODELS["large-v3"|"parakeet-v2"]` :40-41; `MODEL_KEYS`/`ALL_MODEL_KEYS` :51-53 (→ `["turbo"]`); `FALLBACK_KEYS`/`FallbackKey`/`fallbackOf` :54-81; `otherModel` :57; `isEnglishOnly`/`isWhisper`/`liveModelFor` :59-81; `modelKeyOf` :63-78 (drop the parakeet and large-v3 branches → null); `parakeetRow`/`parakeetHome` :104-122; `workerModels` large-v3/parakeet rows :153-208; fallback helpers :233-280; `compareChoices`/`defaultCompare` :302-325; :397-402.
- `api/types.ts`: `ModelKey` union and Parakeet/fallback fields :39, :215-250, :370, :431-510, `translate_engine` :638, :715, :783-786, :1605-1751.
- `components/Models.tsx`: :10, :81-92, :180-188, Final/Live radios :403-495, :533-558, :589-651 (the Large-v3 missing banner :622-639).
- `components/NewTranscription.tsx`: :18-19, Parakeet routed labels / fallback notes :319-330, :364, :405-412, :431.
- `components/JobCard.tsx` :72-135 (Parakeet "Dictionary not used" :135; raw label for old rows). `pages/History.tsx` :22, :809-810. `lib/history.ts` :14-44 (filter options: drop `large-v3`, `parakeet-v2`, `fallback`), :122-148.
- `pages/Compare.tsx` :60-64. `components/TextModel.tsx` :170, :723, :1070-1078 (remove the Translate with engine select). `lib/textmodel.ts:115`.
- `components/WyomingForm.tsx` (engine/fallback/model options, ~45 lines), `components/HomeAssistant.tsx` :225-784, `lib/wyoming.ts` :33-374, `lib/turboAr.ts` :24, :108, :157 (ar-switch notice + "Pick Large-v3 to translate" copy).
- `components/Workers.tsx` :91-204 (Mac native setup: offer Turbo only, drop "Download Large-v3"). `components/Vocabulary.tsx` :9, :208, :529. `lib/dictations.ts` :192, :444, :720-756 (D2). `lib/RecorderContext.tsx:169`, `lib/liveSession.ts:48`, `lib/modelState.ts:15`, `lib/search.ts:196`, `components/CleanupPair.tsx:255`, `components/DictationEntry.tsx:157`, `components/TurboArRow.tsx:293`, `components/CloudWorkerForm.tsx:25` (Groq, D1), `pages/ApiDocs.tsx` :109-182, `pages/Dictation.tsx:90`, `api/client.ts:759`, `styles.css` :3671, :3797, :3834, :3848, :5463 (Parakeet classes).
- `web/mock/server.ts` (~25 spots), `web/e2e-models.cjs` :37-40.
- Tests: delete `parakeet.test.tsx`, `home-assistant-parakeet.test.tsx`; edit `models.test.tsx`, `workers.test.tsx`, `p68-turbo-ar*.test.tsx`, `cloud*.test.tsx`, `dictations-lib.test.ts`, `translate-with.test.tsx`, `history-search.test.tsx`, `home-assistant.test.tsx` and ~35 one-liners.

### CUDA worker (`worker/cuda/`)
- `models.py`: docstring :1-20; VAD :80-84 and `vad_dir`/`vad_snapshot` :481-604; Parakeet provider/env :105-172; `KNOWN["large-v3"]` :322-323 and `PARAKEET_ID` row :324; `ALIASES` :343-350; `download_specs`/allowlist :670-711 (`VAD_REPO`).
- `server.py`: docstring :2-11, :91; `import parakeet` :156; `_parakeet_lock` :218-221; :614, :681, :722; row fields :1016-1064; `_engine_refusal` :1087-1111 (translate refused for every model); `_lock_for` / multi-lock :1134-1153; :1182, :1214, :1230-1235; :1493; long-audio planning :1786-1797; :2187, :2261; :3101 docstring; :3226; `_parakeet_probe` :3335-3355.
- `modelcache.py`: Parakeet engine/CPU twin :52, :187-198 and ~30 more refs (`PARAKEET_LONG_*`, `runs_on_cpu`).
- `parakeet.py`: **delete**. First move `SAMPLE_RATE` (:43), `_decode` (:98) and `audio_seconds` (:81, if still used) into `cohere.py`, which imports them today (`cohere.py:22, :27, :118`). `onnx_asr` is only imported lazily inside the engine, so Cohere loses nothing.
- `downloader.py` :5-6, :136, :217; `idletimers.py:3` (comments).
- `Dockerfile.api`: delete the onnx-asr / onnxruntime-gpu / cuFFT / cuRAND layer :140-160, the cufft/curand entries in `LD_LIBRARY_PATH` :162, `PARAKEET_PROVIDER` :168, and `parakeet.py` in `COPY` :190. The base's CPU `onnxruntime` stays (faster-whisper's VAD needs it).
- `docker-compose.yaml`: allowlist default :62-65 (drop `Systran/faster-whisper-large-v3`, `istupakov/parakeet…`, `istupakov/silero-vad-onnx`), `PARAKEET_*` :66-71, bind mount `parakeet.py` :104.
- `README.md` (20 refs: :9, :231, :235, :256, the Parakeet sections). Comment-only, edit while there: `textmodels.py:632`, `ttsruntime.py:297, :394`, `transcribe.py`.
- Tests: delete `test_parakeet.py`, `test_parakeet_auto.py`. Edit `test_server.py` (183 refs), `test_swap.py`, `test_idle_timers.py`, `test_textgenerate.py`, `test_textmodels.py`, `test_turbo_ar.py`, `test_tts_routes.py`, `test_dashboard_stats.py`, `test_cohere.py`, `test_bug_batch.py`, `test_context_recovery.py`, `test_transcription_handover.py`. **Gotcha:** many of them use `large-v3` as "the second Whisper model" for swap/eviction tests. Use `large-v3-turbo-ar` (still a Whisper row) as the second model instead of deleting the cases.

### Mac worker, setup, dictation
- `worker/worker.py`: `KNOWN_MODELS["…whisper-large-v3-mlx"]` :76; Parakeet add-on rows / engine :33-34, :101-131, :252-268 and ~90 more refs (108 total); docstring.
- `worker/parakeet-requirements.txt` (delete); `worker/setup.sh` :7-9, :41-44, :322-336, :409-413, :423; `Makefile` :27, :33, :52, :132-136 (`setup-parakeet`/`uninstall-parakeet`); `worker/host-helper.sh`, `worker/transcribe_reference.py` (1 ref each); tests `worker/test_worker.py`, `test_worker_qa.py`, delete `test_worker_parakeet.py` + `test_worker_parakeet_qa.py`, `test_setup.py`, `test_agent_install*.sh`, `test_worker_idle.py`.
- Linux dictation: `dictate/linux/whisper-dictate:641` and `gtk4/dictate_gtk4/ui/settings.py:16` `MODEL_PRESETS = ("large-v3-turbo",)` (a typed name still works); `gtk4/dictate_gtk4/history.py:317, :330` and `ui/history_page.py:257, :315` (Re-transcribe default, D2); `dictate.conf.example:12`, `README.md:163`; `dictate_core.py:6687-6699` (self-test fixture `large-v3` → `cohere` or `turbo`). Tests: `test_whisper_dictate.py`, `gtk4/tests/*`, `dictate/testdata/*.json/.conf`.
- Mac dictation (Swift, **can't be built here**): `DictateUI/SettingsModel.swift:26`, `WhisperDictate/Settings.swift:372`, `DictateConsole/ConsoleSections.swift:57, :95, :112-114`, `DictateCore/ConsoleRows.swift:87-94` (keep the raw-name path for old rows), `DictateCore/ConsoleAPI.swift:89`, `DictateCore/Preview.swift:97`, `dictate.conf.example:12`, and the `Tests/` files listed by `git grep`. `dictate/mac/spike/` is frozen: leave it.

### Docs, scripts, tracker
- `docs/API-CONTRACT.md` (185 refs): delete "Parakeet (CUDA worker)" §1315, "Parakeet routing" §1377 and `PARAKEET_PROVIDER=auto` §1705; rewrite the translation, `/v1/models`, settings, Wyoming and Compare sections; **add a "Retired model names" table** (the table in (b)).
- `README.md:7` (+ API section), `docs/OPERATIONS.md:40, :254`, `worker/cuda/README.md`, `dictate/*/README.md`. `AGENTS.md` and `docs/ARCHITECTURE.md` have no refs; check them after the edit.
- `scripts/ha_e2e.sh:141` (`WHISPER_MODEL=large-v3` → `large-v3-turbo`), `scripts/ha_e2e.py:47` (`stt_en` → `cohere`). `qa/spikes/*` and `docs/plans/*`: historical, **leave**.
- `docs/HANDOFF.md` "Current state", plus a dated entry. Tracker `docs/whisper-asr-before-after.md` (22 refs): update the **existing** rows only (no new sections), rebuild the `.html` with `before-after-table`, republish to https://claude.ai/artifact/QQHoo5ASMQdKKPC17HzDy3. `docs/whisper-asr-checklist.md` is an archive: never edit it.

---

## (c) Stages (each verified, reviewed, committed and redeployed on its own, as CLAUDE.md requires)

**S1 — App backend: alias, routing, migration** (backend-dev → qa-engineer → code-reviewer)
Everything under "App backend" + its tests + the migration. After S1 the live app never asks a worker for Large-v3 or Parakeet. The old web still renders (it reads keys that simply vanish). Settings radios for the retired models would get 422, so deploy S2 right after.
Verify: `make test`; `make redeploy-app` + `make verify-live`; real recordings from `~/Downloads` through `/v1` with `model=large-v3` and `model=parakeet` (an English and an Arabic file > 4 s → Cohere; a 2 s clip → Turbo + note); `/v1/audio/translations model=large-v3` with the text model on a **fake/local** provider only; `/v1/models`; `make ha-test`.

**S2 — Web console** (ui-ux-designer CURRENT vs NEW captures of Models, New transcription, Compare, HA listener form, Translate with; owner yes → frontend-dev → qa-engineer → code-reviewer)
Everything under "Web". Removal only, no new UI except the raw-name label for old rows.
Verify: web vitest in Docker; Playwright via `design/whisper-ui/tools/run.sh` at 2560×1440 and 390×844; redeploy; owner check.

**S3a — Free the Parakeet files (owner yes required).** Do this *before* S3 while the old worker still knows the id: `DELETE /models/parakeet-tdt-0.6b-v2` on `:9000` (its own one-folder remover), then remove `/models/models--istupakov--silero-vad-onnx` (6.3 MB) via `docker exec`. Frees ~3.0 GB. No Large-v3 folder is left on this host.

**S3 — CUDA worker** (backend-dev → qa-engineer → code-reviewer)
Everything under "CUDA worker". Build only, then `sh worker/setup.sh gpu-restart` (never `docker compose up` in `worker/cuda`). Verify: worker suite inside the built image; `import server` in the image; Cohere job on a real recording; `model=large-v3` direct on `:9000` → Turbo + `served_by` note; `/v1/audio/translations` → 400; `make ha-test`; `make verify-live`. Then the Docker Hub push (`:latest` only, sanitised), and record the digest and size in HANDOFF. **Expected image shrink: roughly 0.8–0.9 GB** (the Parakeet ORT-GPU layer was measured at +884.7 MB when added; 5.79 GB → ~4.9 GB). Large-v3 never shrank the image because its weights were never baked in. Measure after the build. Clean Docker storage.

**S4 — Mac worker, setup and dictation apps** (backend-dev; frontend-dev for Swift)
`worker/worker.py`, `setup.sh`, `Makefile`, the Mac bundle, the Linux dictation app (testable here: its suite + reinstall per the redeploy rule), Swift edits. The Swift changes stay **unverified until a Mac resumes** (record in HANDOFF → "Resuming on a Mac"). Optional cleanup on a resumed Mac (owner yes): `~/.lmstudio/models/mlx-community/whisper-large-v3-mlx` (3.1 GB), the parakeet weights, `.worker-env/parakeet`.

**S5 — Docs and tracker** (architect drafts the doc wording; tech-lead coordinates)
API-CONTRACT (with the retired-names table), README, OPERATIONS, worker READMEs, HANDOFF, tracker rebuild + republish, one-line counts to the owner. This can run alongside S3/S4, but each doc must match the code that is live.

---

## (d) Risks and owner decisions

**Decisions (only real ones):**
- **D1 — Groq's cloud `whisper-large-v3`** (`cloud_stt.py:57`, `CloudWorkerForm.tsx:25`). This is a model hosted by a cloud provider and picked on a cloud worker, not our local model. Recommended: **keep it** (removing it breaks a configured Groq worker and saves no disk). Alternative: drop it from the cloud catalogue too.
- **D2 — Dictation Re-transcribe default** (was Large-v3, "most accurate", owner 9 Nov). A: Turbo only (+ Turbo-AR). **B (recommended): offer Cohere as the new default** when installed and the take is ≥ 4 s (re-transcribe is a deliberate, slower re-run). B allows Cohere for this one dictation path.
- **D3 — Implicit Cohere and a detected language outside its 14.** Today Final = Cohere fails such a job (`runner.py:723`). Large-v3 read every language, so an aliased caller would now fail where it used to work. Recommended: for implicit Cohere only, run Turbo with a note. Side effect: console jobs with Final = Cohere also get Turbo instead of an error for those languages.

**Risks:**
- **`large-v3-turbo` collateral.** Most "large-v3" strings are Turbo's own names. Edits must be per-line, never a blanket sed. The reviewer must check that `/v1/models`, Turbo-AR ids and Groq names survive.
- **Runner deletion is large** (P11 routing, ~300 lines in `runner.py:1009-1311`, plus the chunk loop). There is a regression risk for Cohere jobs that share the chunk loop (`runner.py:771-810`). Mitigation: the Cohere job tests (`test_cohere_jobs.py`) and a real-recording run before commit.
- **`cohere.py` imports `parakeet.py`** for decode. Move the helpers first, or the worker can't start Cohere.
- **Mac Live/Final after migration:** Final = Cohere falls back to Turbo (with a note). Live default → Turbo via the new line. A Mac listener migrated to `cohere` will answer "isn't available" until the owner sets it to Turbo. The Mac is paused, and the live Linux DB has no such rows.
- **Swift edits can't be compiled on Linux**, so they ship untested until a Mac resumes.
- **Direct worker callers** naming `large-v3` get Turbo (not Cohere), with a `served_by` note. That is documented, not silent.
- `translate_engine` stays as a read/write field with one value (kept for API compatibility). The `jobs` columns for Parakeet routing stay (no SQLite column drops).

## Testing strategy
- **Unit (app):** `check_model` for each retired alias × `allow_cohere` (Cohere vs Turbo); `retired()`; `asked` false for aliases; the migration on a seeded DB (settings, listeners incl. auto/ar/en, queued jobs, finished jobs untouched); `TRANSLATE_ENGINES`; `/v1/models` list.
- **Integration (app, fakes only, no provider keys):** `/v1` transcriptions alias → Cohere (≥ 4 s), Turbo (< 4 s), Turbo on the native FakeWorker without Cohere, Turbo for out-of-14 (D3); dictation take alias → Turbo; translations alias → text-model path / 409 `no_text_model`; Wyoming preset fallbacks; Compare choices; Live settings-default fallback.
- **Worker:** the suite in the built image; unknown-name fallback for `large-v3`; translate → 400; Cohere decode after the helper move; `/health` rows without Parakeet/Large-v3; download allowlist.
- **Web:** vitest for `models.ts`, Compare, Models, NewTranscription, WyomingForm, History filter + raw label for an old `large-v3` job; Playwright captures for S2.
- **E2E:** `make ha-test`; real `~/Downloads` recordings (English, Arabic, a short clip) via the console and `/v1` after each deploy; `make verify-live`.

Skipped / not checked: the Mac/Swift build, Hermes's exact request body (inferred `whisper-1` from HANDOFF), and per-line review of the ~150 test files (listed by count, not line).
