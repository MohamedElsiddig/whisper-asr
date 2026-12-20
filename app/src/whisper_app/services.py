"""Wires the components together and holds the shared ingestion path (console, /v1, MCP)."""
import asyncio
import json
import logging
import os
import shutil
import wave
from datetime import datetime, timezone

import numpy as np

from .channels import merge_mono
from .audio import EXT_MIME, DecodeError, pick_extension, probe_channels, probe_duration
from .api_keys import ApiKeys
from .auth import AccessGuard
from .cleanup import CleanupService
from .cloud_stt import status_for
from .config import LANGS, Settings
from .db import Database
from .docs_gen.prompt_store import PromptStore
from .docs_gen.service import DocumentService
from .edits import EditService
from .embeddings import DEFAULT_MODEL as EMBED_MODEL, EmbeddingIndex
from .events import Broker, ChangeFeed
from .gpu_share import GpuShare
from .health import HealthMonitor
from .history import CLEARING_MESSAGE, HistoryClear
from .host import HostHelper
from .assistant import Assistant
from .calendars import Calendars, get_event
from .dictations import Dictations
from .ids import now_iso, ulid
from .imports import DISABLED_MESSAGE, MAX_CONCURRENT, FetchManager, LinkError
from .jobs import (SOURCE_HOMEASSISTANT, JobStore, MarksInvalid, TASK_TRANSCRIBE, TASK_TRANSLATE, TASKS, parse_marks,
                   remove_file)
from .dictation_preview import PreviewManager
from .live import LiveManager
from .models import (_field, COHERE, cohere_languages_message, DEFAULT_FALLBACK, job_default, DEFAULT_MODEL, DISPLAY, ENGINE, LANGUAGES, PARAKEET, english_only_message,
                     english_only_unknown_message, PARAKEET_MIN_EN_PROB, TRANSLATE_MODEL, TURBO_AR,
                     ModelInvalid, arabic_only_message, check_fallback, check_model, for_task, models_capable, supports,
                     translate_missing, turbo_ar_translate_message, worker_id_for)
from .variants import VariantService
from .providers import ProviderClients, ProviderStore
from .runner import AUTO_RESTRICTED_SOURCES, JobRunner
from .meetings import Meetings
from .notes import BUILTIN_TEMPLATES, NoteError, Notes
from .notes_mac import NotesMac
from .notes_ai import NotesAi
from .notes_chat import NotesChat
from .connectors import Connectors
from .people import PeopleService
from .search import SearchIndex
from .speaker_names import SpeakerNames
from .speakers import VOICE_MATCH_THRESHOLD, SpeakerService
from .text_models import BUILTIN_NO_BLOCK, BUILTIN_OFFLINE, TextModelService
from .uploads import ParsedUpload, UploadError, check_free_space, receive_upload
from .tts_paradee import ParadeeEngine
from .tts_supertonic import SupertonicEngine
from .utterance import ParakeetEngine, WhisperEngine
from .voice_models import SampleCache, VoiceModels
from .vocabulary import BUDGET_CHARS, Vocabulary, VocabularyStore
from .worker_client import (IDLE_KINDS, TranscriptionWorker, WorkerBusy, WorkerError, WorkerOffline,
                            WorkerStatusError, idle_block)
from .workers import WorkerPool, WorkerStore, is_cloud
from .wyoming_listeners import Limits, ListenerStore, NetConfig, WyomingManager
from .lm_proxy import LmProxyManager, ProxyLimits
from .wyoming_server import ListenerConfig, UtteranceRecord
from . import audio_translate, boost, retention

log = logging.getLogger(__name__)
MAX_PROMPT = 2000
UNSUPPORTED = ("unsupported file type (audio: ogg, opus, wav, m4a, mp3, flac, webm, aac; "
               "video: mp4, mov, mkv, m4v, webm)")


class IngestError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code            # a machine-readable reason where a client needs one (e.g. model_not_installed)


# P6 (docs/plans/CLOUD-PLAN.md section 4): the only job sources that may run on a cloud worker (the owner picks it, or it is
# the "default for new transcriptions"). Live, dictation, Home Assistant, MCP and /v1 are always local.
CLOUD_SOURCES = frozenset({"upload", "record", "link", "meeting"})   # P5: a meeting follows normal routing (owner 10 Nov)

IDLE_OPTIONS = [1, 2, 5, 10, 15, 30, 60, 120, 480, 1440, "never"]   # the card's choices (#64n)
IDLE_UPDATE_NEEDED = {"supported": False, "reason": "worker_update_needed"}


def _whole_minutes(v):
    """5.0 → 5 (a float setting read back from a legacy store); anything else unchanged ("never", 0.5, None)."""
    return int(v) if isinstance(v, float) and v.is_integer() else v


class IdleError(Exception):
    """A refusal of `GET/PUT /api/workers/{id}/idle` with the contract's body (`error` code + extra keys)."""

    def __init__(self, status: int, code: str, detail: str, **extra):
        super().__init__(detail)
        self.status = status
        self.body = {"error": code, "detail": detail, **extra}


class Services:
    def __init__(self, settings: Settings, worker: TranscriptionWorker | None = None,
                 provider_clients: ProviderClients | None = None, worker_transport=None, text_transport=None,
                 tts_transport=None, tts_download_transport=None, lm_proxy_transport=None, speaker_engine=None):
        self.settings = settings
        os.makedirs(settings.data_dir, exist_ok=True)
        self.db = Database(settings.db_path)
        # The optional access password (2026-10-23). Created before _seed_settings, which may hash APP_PASSWORD.
        self.auth = AccessGuard(self.db, iterations=settings.auth_pbkdf2_iterations,
                                max_failures=settings.auth_max_failures)
        # API keys per client (api_keys.py): seeds the legacy `API_KEY` row; the LM Studio proxy's key is synced below.
        self.api_keys = ApiKeys(self.db, env_api_key=settings.api_key)
        self.uploads = settings.sub("uploads")
        self.tmp = settings.sub("tmp")
        settings.sub("docs")
        self._seed_settings()
        self._farfield: dict | None = None      # #70: the cached switch (see farfield_options)
        self.farfield_options()                 # primed here, off the event loop
        self.store = JobStore(self.db, settings.default_speed_x)
        # P3.8 S3: the word index (segments_fts). Created before the runner/variants, whose hooks write to it.
        self.search = SearchIndex(self.db, self.store)
        self.search_task: asyncio.Task | None = None
        self._search_reindex_pending = False   # a reindex asked for while the boot backfill was indexing
        self._index_tasks: set[asyncio.Task] = set()   # completion index writes (threads), awaited on stop
        # P3.8 S7: the paragraph index for meaning search. Attached to the word index, so every mutation hook
        # (completion, refilter, variant, edit, delete) keeps both indexes current — no second set of hooks.
        self.embeddings = EmbeddingIndex(self.db, self.store, self.runtime_settings)
        self.search.embeddings = self.embeddings
        self._stopping = False
        self.vocabulary = Vocabulary(VocabularyStore(self.db), self.runtime_settings)
        self.broker = Broker()
        # #69: live screen updates — every committed write to a console topic becomes one `change` event
        self.changes = ChangeFeed(self.broker)
        self.db.on_write = self.changes.on_db_write
        self.auth.on_change = self._auth_changed
        self.workers = WorkerStore(self.db)
        # P7: the builtin "This Mac" is a native MLX worker, so it exists on macOS only. The host
        # helper's detection (host.json) is the app's only view of the platform; unknown keeps the
        # old behaviour (a Mac with the helper not started yet).
        platform = None
        try:
            with open(os.path.join(settings.helper_dir, "host.json"), encoding="utf-8") as f:
                platform = (json.load(f) or {}).get("platform")
        except (OSError, ValueError):
            pass
        self.platform = platform
        self.workers.seed_builtin(settings.worker_url, settings.worker_token, platform=platform)
        # #50 S0: the CUDA worker this app starts itself reads the same WORKER_TOKEN, and its row is an
        # openai_compatible one (it sends `Authorization: Bearer`), so mirror .env into it on every boot.
        self.workers.seed_local_cuda_token(settings.worker_token)
        # `worker` (tests) replaces the client of the built-in "This Mac" worker
        self.pool = WorkerPool(self.workers, tmp_dir=self.tmp, probe_ttl=settings.worker_probe_ttl,
                               builtin_client=worker, transport=worker_transport)
        self.health = HealthMonitor(self.pool.default_client, self.db, self.broker, self.runtime_settings,
                                    self.store.counts, settings.max_upload_mb, ready_fn=self.pool.ready_count,
                                    restarts_fn=lambda: self.pool.restarts.summary((self.workers.default() or {"id": None})["id"]))
        self.health.setup_file = settings.worker_setup_file
        self.health.setup_mode = (settings.setup_mode or "").strip().lower()
        self.pool.setup_state_fn = lambda: self.health.setup()["status"]
        self.pool.platform_fn = lambda: (self.host.platform() if getattr(self, "host", None) is not None
                                         else self.platform) or "unknown"
        self.health.process_fn = lambda h: self.pool.restarts.note_process(self.workers.default()["id"], h) \
            if h.get("backend") == "mlx" else None
        self.runner = JobRunner(self.store, self.pool, self.broker, self.health, self.tmp,
                                settings.worker_retry_sec, lambda: self.runtime_settings()["audio_retention_days"],
                                filler_on=lambda: self.runtime_settings()["filler_filter"],
                                call_rule_on=lambda: self.runtime_settings()["filler_call_rule"],
                                echo_on=lambda: self.runtime_settings()["echo_filter"],
                                prompt_fn=self.vocabulary.compose_for_job,
                                quiet_opts=lambda: boost.options(self.runtime_settings()),
                                default_language=lambda: self.runtime_settings()["default_language"],
                                parakeet_fallback=lambda: self.runtime_settings()["parakeet_fallback_model"],
                                on_complete=self._job_complete)
        self.providers = ProviderStore(self.db)
        self.providers.seed_from_env(settings)
        # One credential-free clients object for cloud generation and model lists (tests inject fakes).
        self.provider_clients = provider_clients or ProviderClients()
        # GS-1: Smart GPU sharing — one base for clean-ups, translations, dictation clean-up (and Wyoming later).
        self.gpu_share = GpuShare(read_setting=lambda k, d=None: self.db.get_setting(k, d),
                                  write_setting=lambda k, v: self.db.set_setting(k, v),
                                  workers=self.workers, pool=self.pool, http_transport=text_transport,
                                  # review W2: a job keeps its worker in `runner.active` for all its chunks;
                                  # a live session holds its worker's Whisper for as long as it is open
                                  whisper_in_use=lambda wid: wid in self.runner.active or self.live.active_on(wid),
                                  host_info=lambda: self.host.host_file())   # BUG-2: this host's LAN names/IPs
        # P3.8 S5 + #44: the selectable text model (LM Studio / Ollama / the worker's built-in / cloud) and
        # clean up. The built-in's band and numbers are the worker's (`/health` `text_model`); the app only
        # forwards them and adds the owner's saved choice.
        self.text_models = TextModelService(
            self.runtime_settings, self.providers, self.provider_clients,
            write_setting=lambda k, v: self.db.set_setting(k, v),
            read_setting=lambda k, d=None: self.db.get_setting(k, d),
            builtin_fn=self._builtin_text_generate, builtin_state=self._builtin_text_state,
            builtin_info=self._builtin_text_info, builtin_block=self._builtin_text_block,
            builtin_action=self._builtin_text_action, builtin_context=self._builtin_text_context,
            builtin_refresh=self._refresh_worker_health,
            custom_inspect=self._text_custom_inspect, custom_add=self._text_custom_add,
            custom_remove=self._text_custom_delete,
            # #54: an LM Studio model is loaded only when nothing is loaded; Whisper gives its VRAM back first.
            # The worker client owns how that is done (`POST /unload` on a native worker, the resident model's
            # own unload route on our CUDA worker).
            whisper_unload=lambda: self.pool.default_client().unload(), http_transport=text_transport,
            gpu_share=self.gpu_share)
        self.gpu_share.attach(self.text_models)
        # BUG-7: the transcription path makes the speech-side decision before the worker loads its model. Set
        # here because the runner exists before the base does.
        self.runner.gpu_share = self.gpu_share
        self.cleanup = CleanupService(self.db, self.store, self.text_models, self.runner.publish)
        self.store.cleanup = self.cleanup
        # P3.8 S6: saved line edits — the stored text, the search index, learning and the clean-up's stale mark.
        self.edits = EditService(self.db, self.store, self.search, self.vocabulary, self.cleanup,
                                 self.runner.publish, self.broker)
        self.health.features_fn = lambda: {**self.text_models.features(), "notes": True}   # P9: older servers lack it
        self.docs = DocumentService(self.store, self.providers, self.provider_clients,
                                    data_dir=settings.data_dir, output_dir=settings.output_dir,
                                    host_output_dir=settings.host_output_path, chromium=settings.chromium_path,
                                    publish=self.runner.publish, prompts=PromptStore(self.db),
                                    machine_label=self.health.machine_label,
                                    cleaned_segments=self.cleanup.segments)
        self.docs.thinking_level = lambda: self.text_models.thinking_level("documents")     # A64
        # BUG-7: the speech-side decision for Live too
        self.live = LiveManager(self.pool, self.tmp, self.runtime_settings, self.health, vocabulary=self.vocabulary,
                                gpu_share=self.gpu_share, text_models=self.text_models)
        # P8.1 item 5: the dictation streaming preview rides Live's engine at the lowest priority
        self.dictation_preview = PreviewManager(self.live, self.pool, self.tmp, self.runtime_settings,
                                                gpu_share=self.gpu_share,
                                                batch_active=lambda wid: wid in self.runner.active)
        # P3.8 S4: link import — yt-dlp runs in this container, then the file joins the normal queue.
        self.fetch = FetchManager(self.store, settings.sub("imports"), self.uploads, self.runtime_settings,
                                  self.runner.publish, self.import_fetched, max_concurrent=MAX_CONCURRENT)
        self.health.ytdlp_version_fn = lambda: self.fetch.version
        self.variants = VariantService(self.db, self.store, self.runner, self.broker, self.uploads,
                                       settings.data_dir, self.refilter, self.runtime_settings,
                                       on_delete=self.search.delete_job, cleanup=self.cleanup)
        self.host = HostHelper(settings.helper_dir, settings.helper_requests_dir, db=self.db, workers=self.workers,
                               pool=self.pool, health=self.health, broker=self.broker, runner=self.runner,
                               setup_mode=settings.setup_mode, worker_token=settings.worker_token)
        self.host.sessions_on = lambda wid: int(self.live.active_on(wid)) + self.dictation_preview.active_on(wid)   # A76: truthy = any session holds it
        self.health.mode_fn = self.host.mode_hint
        # Live sessions hold the default worker's model warm (idle unload floor) while they are open.
        self.health.live_delay_fn = self.live.live_delay_sec
        self.health.idle_floor_fn = lambda: self.live.idle_floor((self.workers.default() or {"id": None})["id"])
        self.download_task: asyncio.Task | None = None
        self.store.titles_fn = self.docs.backfill_titles
        # P4 S1: who spoke which line. `speaker_engine` stays None until the real engine is plugged in (after the
        # S0 spike); without one the step never runs and the API answers 409 `no_engine`.
        self.people = PeopleService(self.db, self.search)
        self.speakers = SpeakerService(self.db, self.store, self.search, self.runner, self.broker,
                                       self.runtime_settings, self.tmp, speaker_engine, self.people)
        self.store.speakers = self.speakers
        self.speaker_names = SpeakerNames(self.db, self.store, self.speakers, self.text_models)   # S4b (A87)
        self.speakers.on_done = self._speakers_done
        self.runner.speakers_wanted = self.speakers.eligible
        self.runner.keep_audio_for = self.speakers.audio_due      # audio retention 0 waits for the step
        self.variants.after_swap = self.speakers.realign
        self._refiltering: set[str] = set()
        self.speakers.busy = self._lines_busy
        # change 43 (P8 · clear all history): the one destructive action, wired last so every collaborator it
        # has to quieten (documents, clean-ups, fetches, the runner) already exists.
        self.history = HistoryClear(settings=settings, db=self.db, store=self.store, search=self.search,
                                    embeddings=self.embeddings, broker=self.broker, docs=self.docs,
                                    cleanup=self.cleanup, runner=self.runner, fetch=self.fetch,
                                    health=self.health)
        self.notes = Notes(self.db)             # P9 B1: notes, folders, Trash (its schema runs here)
        self.notes_mac = NotesMac(self.db, self.notes)   # P9 B5: the Mac's Inbox append + Undo
        self.notes.search = self.search         # P9 B2b: transcript + meaning hits in notes search
        self.notes_ai = NotesAi(self.db, self.notes, self.store, self.text_models)   # P9 B2a: AI summary
        self.notes_ai.speakers = self.speakers
        self.people.on_voice = self.notes_ai.voice_changed   # owner's voice saved / This is me: re-match past recordings
        self.connectors = Connectors(self.db, self.notes)   # P9.2: Slack / Linear / GitHub, the one note send
        self.notes_chat = NotesChat(self.db, self.notes, self.notes_ai, self.store, self.text_models)   # P9 B3: chat
        self.meetings = Meetings(self)          # P5 S2: meetings, attendees, action items (a side table of the jobs)
        self.docs.meeting_context = self.meetings.doc_context
        self.calendars = Calendars(self.db, settings=settings)     # P5 S3: ICS calendars (polled in start())
        self.meetings.event_lookup = lambda account_id, uid, starts_at: get_event(self.db, account_id, uid, starts_at)
        self.dictations = Dictations(self)      # P8.1 item 1: the dictation history (a side table of the jobs)
        self.assistant = Assistant(self)        # P8.1 item 4: the assistant key (tasks live in memory)
        # P10 MW2: Wyoming listeners for Home Assistant (one table for speech-to-text and text-to-speech).
        # Stage MT: Paradee (English, the tts-paradee companion) , Supertonic 3 (Arabic, the same companion).
        self.whisper_engine = WhisperEngine(self.pool, self.runtime_settings, self.vocabulary, self.tmp,
                                            gpu_share=self.gpu_share)   # BUG-7: the speech-side decision too
        self.parakeet_engine = ParakeetEngine(self.whisper_engine)   # P11 S3: Home Assistant English on Parakeet
        self.paradee = ParadeeEngine(settings.tts_paradee_url, transport=tts_transport)
        self.supertonic = SupertonicEngine(settings.tts_paradee_url, transport=tts_transport)   # same companion
        self.tts_samples = SampleCache()
        wy_net = NetConfig.from_settings(settings)
        wy_limits = Limits.from_settings(settings)
        self.wyoming_listeners = ListenerStore(self.db, net=wy_net, max_listeners=wy_limits.max_listeners,
                                               worker_exists=lambda wid: self.workers.row(wid) is not None,
                                               worker_is_cloud=lambda wid: is_cloud(self.workers.row(wid)))
        self.wyoming = WyomingManager(self.wyoming_listeners,
                                      engines={("stt", "whisper"): lambda _cfg: self.whisper_engine,
                                               ("stt", "parakeet"): lambda _cfg: self.parakeet_engine,
                                               ("tts", "paradee"): lambda _cfg: self.paradee,
                                               ("tts", "supertonic"): lambda _cfg: self.supertonic},
                                      net=wy_net, limits=wy_limits, on_result=self.store_utterance_job,
                                      platform=lambda: self.host.host_file().get("platform"),
                                      turbo_ar_possible=self._turbo_ar_possible,
                                      cohere_possible=self._cohere_possible, enhance_fn=self.farfield_options)
        # #68: when a probe lists the dialect Turbo (downloaded or not), the Arabic Large-v3 listeners switch to it, once.
        def _models_listed(wid, listed):
            default = self.workers.default()
            return self.wyoming.worker_models(wid, listed, default["id"] if default else None)

        self.pool.models_hook = _models_listed
        self.voice_models = VoiceModels(settings.tts_models_dir, paradee=self.paradee,
                                        listeners=self.wyoming_listeners,
                                        supertonic=self.supertonic,
                                        transport=tts_download_transport)
        self.voice_models.manager = self.wyoming
        # P10 MP: the LM Studio conversation proxy (:10320) — the Wording LM Studio address + token, GPU sharing's
        # in-flight count; `lm_proxy_transport` is the tests' fake LM Studio.
        self.lm_proxy = LmProxyManager(read_setting=lambda k, d=None: self.db.get_setting(k, d),
                                       write_setting=lambda k, v: self.db.set_setting(k, v), net=wy_net,
                                       limits=ProxyLimits.from_settings(settings), text_models=self.text_models,
                                       in_flight=self.gpu_share.in_flight,
                                       platform=lambda: self.host.host_file().get("platform"),
                                       transport=lm_proxy_transport, keys=self.api_keys)
        self._tasks: list[asyncio.Task] = []
        self._wire_changes()

    def _wire_changes(self) -> None:
        """#69 S2: the runtime sources (not DB rows) that tell the console something changed."""
        bump = self.changes.bump_runtime
        self.pool.change_fn = bump                           # a worker's probe fingerprint moved: workers, models
        self.pool.fast_fn = lambda: self.broker.subscriber_count > 0     # a console is open
        self.health.change_fn = bump                         # the built-in text model's download / residency
        self.health.fast_fn = self.pool.fast_active          # 2 s only for a console + an enabled GPU worker
        self.health.gpu_fn = lambda: self.pool.gpu_row(self.workers.default())
        self.host.change_fn = bump                           # dictation setup actions and the helper's dictate.json
        self.voice_models.change_fn = bump                   # a voice model's download / removal
        self.voice_models.downloader.change_fn = bump
        self.wyoming.change_fn = bump                        # a listener started, stopped or failed to bind
        self.gpu_share.change_fn = bump                      # a model was evicted
        self.embeddings.change_fn = bump                     # the meaning index build started / ended
        self.lm_proxy.proxy.ring.on_change = lambda: bump("lm_proxy")   # Recent requests and counters

    def _auth_changed(self) -> None:
        """A password set or cleared: other open consoles must sign in (or out) at once. The `auth` event goes
        out first, then every stream closes and the console reconnects through the new gate."""
        self.changes.bump_runtime("auth")          # also for a change made out of process (reset_password), seen on reload
        self.changes.flush("auth")
        self.changes.close_all()

    def _turbo_ar_possible(self) -> bool:
        """#68: the default worker lists the dialect Turbo (our CUDA worker or a Mac's native worker, both once on this
        version; never a cloud worker): it can be downloaded there, so a new Arabic listener starts on it (Large-v3
        answers until it is)."""
        default = self.workers.default()
        if default is None or is_cloud(default):
            return False
        if not isinstance(_field(default, "models"), (list, tuple)):    # not probed yet: the pre-Mac rule (CUDA only)
            return default["kind"] != "native"
        return supports(default, TURBO_AR)

    def _cohere_possible(self) -> bool:
        """The default worker lists Cohere Transcribe 2 (the CUDA worker): a new English listener starts on it."""
        default = self.workers.default()
        return default is not None and not is_cloud(default) and supports(default, COHERE)

    # --- lifecycle ---
    async def start(self) -> None:
        self.changes.attach_loop()
        n = self.store.recover_running()
        if n:
            log.info("restart recovery: %d running job(s) re-queued", n)
        if audio_translate.recover(self):     # before the queue starts: an orphan backup must never run
            log.info("restart recovery: interrupted dictation translation(s) cleared")
        if self.dictations.recover():         # P8.1: a console re-transcribe died with the app
            log.info("restart recovery: interrupted dictation re-transcribe(s) marked failed")
        # P3.8 S5: a clean-up's task died with the app; its state becomes "failed" (the original is untouched).
        if self.cleanup.recover():
            log.info("restart recovery: interrupted clean-up(s) marked failed")
        # P3.8 S4: no link fetch survives a restart, and the dialog footer wants the yt-dlp version once.
        self.fetch.cleanup_leftovers()
        await asyncio.to_thread(lambda: self.fetch.version)
        # Keep decoded PCM of queued jobs (resume from the last finished chunk); drop everything else.
        live = {r["id"] for r in self.db.all("SELECT id FROM jobs WHERE status IN ('queued','running')")}
        for name in os.listdir(self.tmp):
            if name.split(".", 1)[0] not in live or not name.endswith(".f32"):
                remove_file(os.path.join(self.tmp, name))
        await self.health.refresh()
        await self.health.sync_idle_setting()
        self.health.workers_ready = await self.pool.ready_count()
        # P3.8 S3: index finished jobs that are missing from segments_fts (never blocks the boot). A reindex
        # requested while this runs is queued, not dropped.
        backfill = asyncio.create_task(self.search.backfill(), name="search-backfill")
        backfill.add_done_callback(self._search_boot_done)
        # P3.8 S7: keep the meaning index caught up while the mode is on (incremental; a fresh enable indexes
        # everything once, in the background — the console's `Build index` is not required for old jobs).
        if self.embeddings.enabled:
            self.embeddings.start()
        self._tasks = [
            asyncio.create_task(self.runner.run_forever(), name="queue"),
            asyncio.create_task(self.health.run_forever(), name="health"),
            asyncio.create_task(retention.run_forever(self.sweep_now), name="retention"),
            asyncio.create_task(self.live.run_forever(), name="live-expiry"),
            asyncio.create_task(self.dictation_preview.run_forever(), name="dictation-preview"),
            asyncio.create_task(self.host.run_forever(), name="host-helper"),
            asyncio.create_task(self.api_keys.run_forever(), name="api-key-usage"),
            asyncio.create_task(self.calendars.run_forever(), name="calendars"),
            backfill,
        ]
        self.speakers.start()
        # Stage MT: partial voice-model downloads from a previous run are removed (never raises).
        try:
            await self.voice_models.start()
        except Exception as e:                              # noqa: BLE001 - the console must still start
            log.warning("tts: voice-model sweep failed (%s)", type(e).__name__)
        # P10 MW2: last, so a listener never answers before the workers and the queue are up (never raises).
        await self.wyoming.start()
        await self.lm_proxy.start()                         # P10 MP: last (never raises)

    async def stop(self) -> None:
        self._stopping = True
        self.changes.close_all()                            # #69: end the SSE streams; the console reconnects
        await self.lm_proxy.stop()                          # P10 MP: first — no new LM Studio turn starts
        # P10 MW2: first — no new utterance may start (or write History) while the rest shuts down.
        await self.wyoming.stop()
        await self.voice_models.aclose()                    # stage MT: a voice download in flight is cancelled
        await self.paradee.aclose()
        await self.supertonic.aclose()
        tasks = [*self._tasks, *([self.search_task] if self.search_task else [])]
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        # change 43: a clear runs in a thread that cannot be interrupted, so it is cancelled and waited for
        # first — before the meaning index stops and before the DB closes underneath it.
        await self.speakers.stop()
        await self.speaker_names.stop()
        await self.notes_ai.stop()
        await self.history.close()
        await self.dictations.close()                       # P8.1: console re-transcribe runs stop before the DB closes
        # A completion index write runs in a thread: let it finish (and swallow its error) before the DB closes.
        pending = [t for t in self._index_tasks if not t.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        # P3.8 S7: same for the meaning index — stop the build and wait for the batch in flight (a thread cannot
        # be interrupted, and the DB is about to close underneath it).
        await self.embeddings.close()
        await self.runner.stop()
        await self.cleanup.close()
        await self.fetch.close_all()
        await self.live.close_all()
        await self.dictation_preview.close_all()
        await self.pool.aclose()
        try:
            self.api_keys.flush()                           # the usage buffered since the last flush
        except Exception as e:                              # noqa: BLE001 - shutdown goes on
            log.warning("api keys: final usage flush failed (%s)", type(e).__name__)
        self.db.close()

    def _speakers_done(self, job_id: str) -> None:
        """After a finished speakers step: suggest names (A87), then draft the owner's notes (auto notes)."""
        self.speaker_names.start(job_id)
        self.notes_ai.auto_draft(job_id)

    # --- search index hooks ---
    def _job_complete(self, job_id: str) -> None:
        """Runner hook: a finished job becomes a variant (A/B run) first — that removes the run's job and its
        index rows — then the job's segments are indexed for search. The write runs in a thread so a large
        transcript never blocks the event loop; the task is tracked and awaited on stop.
        Translate with = Text model (13 Dec): the translation runs first, so the hooks below read its English."""
        row = self.store.row(job_id)
        if row is not None and row["translate_after"]:
            task = asyncio.create_task(self._translate_then_complete(job_id), name=f"translate-{job_id}")
            self._index_tasks.add(task)                    # awaited on stop, like the index writes
            task.add_done_callback(self._index_done)
        else:
            self._complete_hooks(job_id)

    async def _translate_then_complete(self, job_id: str) -> None:
        try:
            await audio_translate.translate_job(self, job_id)
        except Exception:                                   # noqa: BLE001 - the hooks below must still run
            log.exception("translate with: job %s failed outside its batches", job_id)
        finally:
            self._complete_hooks(job_id)

    def _complete_hooks(self, job_id: str) -> None:
        try:
            self.variants.on_complete(job_id)
        except Exception:                                   # noqa: BLE001 - must not skip the speakers hook
            log.exception("variants: completion hook failed for %s", job_id)
        self.speakers.on_complete(job_id)
        self._index_soon(job_id)
        try:
            self.notes.auto_create(job_id)                  # P9 B1: one note per finished console recording
            # no speakers step coming (a call still has its You lane): draft now; else the step's on_done does it
            row = self.store.row(job_id)
            if row is not None and row["speakers_status"] not in ("queued", "running"):
                self.notes_ai.auto_draft(job_id)
        except Exception:                                   # noqa: BLE001 - a note problem never fails a job
            log.exception("notes: auto-create failed for %s", job_id)
        # P3.8 S5: `cleanup_auto` (off by default, D8) — a background hook that never raises and never uses cloud.
        # Not a take a dictation translation holds: its English replaces these segments (and needs the text model).
        if self.runtime_settings()["cleanup_auto"] and job_id not in self.runner.held_ids():
            self.cleanup.start_auto(job_id)

    def _index_soon(self, job_id: str) -> None:
        task = asyncio.create_task(self._index_job(job_id), name=f"search-index-{job_id}")
        self._index_tasks.add(task)
        task.add_done_callback(self._index_done)

    async def store_utterance_job(self, cfg: ListenerConfig, rec: UtteranceRecord) -> None:
        """P10 MW2 History: a speech-to-text listener with `keep_in_history` turns each recognised utterance into a
        finished job (source `homeassistant`, one segment, the audio as uploads/{id}.wav). It is published to the
        SSE feed and indexed for search, but no completion hook runs (no auto clean-up, no variants), and it is
        left out of Throughput (JobStore). Silent / failed requests never get here (the server skips them).
        On a failure the WAV is removed and only the exception type is logged."""
        result = rec.result
        if cfg.type != "stt" or not cfg.keep_in_history or result is None or result.silent or not result.text:
            return
        if self._stopping or self.history.deleting:     # W2: never write into an archive being cleared
            return
        job_id = ulid()
        path = os.path.join(self.uploads, f"{job_id}.wav")
        audio_sec = len(rec.pcm) / 16000
        try:
            write = asyncio.ensure_future(asyncio.to_thread(_write_wav16k, path, rec.pcm))
            try:
                await asyncio.shield(write)
            except BaseException:
                # N1: cancelled (or the write failed). The thread may still be writing, so the partial WAV is removed
                # once it is really done; then the error goes on.
                write.add_done_callback(lambda f: (f.cancelled() or f.exception(), remove_file(path)))
                raise
            if self._stopping or self.history.deleting:     # a clear (or shutdown) began while the WAV was written
                remove_file(path)
                return
            size = os.path.getsize(path)
            model = result.model or cfg.model
            stamp = rec.at.astimezone().strftime("%H:%M:%S")
            self.store.create_finished(
                job_id=job_id, filename=f"Home Assistant · {cfg.name} · {stamp}", source=SOURCE_HOMEASSISTANT,
                size_bytes=size, audio_sec=audio_sec, language_req=cfg.language,
                language=result.language or rec.language_req,
                language_source="chosen" if cfg.language in ("en", "ar") else "detected",
                text=result.text, audio_path=path, audio_mime=EXT_MIME["wav"], model=model,
                worker_id=result.worker_id, worker_label=result.worker_name,
                transcribed_by=((DISPLAY[COHERE] if model == COHERE else
                                 f"{'Parakeet' if ENGINE.get(model) == 'parakeet' else 'Whisper'} "
                                 f"{DISPLAY.get(model, model)}") if model else None),
                processing_sec=max(result.latency_ms, 1) / 1000, vocabulary=cfg.vocabulary,
                created_at=rec.at.isoformat(timespec="milliseconds").replace("+00:00", "Z"))
        except Exception as e:                              # noqa: BLE001 - never the message (may carry text)
            remove_file(path)
            log.error("wyoming listener=%s could not keep the utterance in History (%s)", cfg.id, type(e).__name__)
            return
        self.runner.publish(job_id)
        self._index_soon(job_id)

    async def _index_job(self, job_id: str) -> None:
        await asyncio.to_thread(self.search.index_job, job_id)

    def _index_done(self, task: asyncio.Task) -> None:
        self._index_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            # The job is still searchable from the boot backfill (search_indexed_at is unchanged); never crash.
            log.error("search: indexing a finished job failed", exc_info=task.exception())

    def _search_boot_done(self, _task: asyncio.Task) -> None:
        """The boot backfill finished: run a reindex that was requested while it was indexing."""
        if self._search_reindex_pending:
            self._search_reindex_pending = False
            self.start_search_reindex()

    def start_search_reindex(self) -> bool:
        """POST /api/search/reindex: rebuild the whole word index in the background (one run at a time).
        A request that lands while the boot backfill is indexing is queued for when it finishes, so it is
        never a silent no-op. Returns False only when a rebuild is already running (or the app is stopping)."""
        if self._stopping:
            return False
        if self.search_task is not None and not self.search_task.done():
            return False
        if self.search.busy:                       # the boot backfill is indexing
            self._search_reindex_pending = True
            return True
        self.search_task = asyncio.create_task(self.search.backfill(force=True), name="search-reindex")
        return True

    # --- runtime settings (DB) ---
    def _seed_settings(self) -> None:
        s = self.settings
        lang = s.default_language if s.default_language in LANGS else "auto"
        seeds = {k: s.retention_seed(k) for k in retention.WINDOWS}
        seeds.update(model_idle_unload_min=s.model_idle_unload_min, default_language=lang, filler_filter=True,
                     filler_call_rule=True, echo_filter=True, live_default=False, live_latency="balanced",
                     final_model=DEFAULT_MODEL, live_model=DEFAULT_MODEL,
                     parakeet_fallback_model=DEFAULT_FALLBACK,      # P11 MR: what runs when audio is not English
                     vocabulary_on=True, vocabulary_budget_chars=BUDGET_CHARS,
                     # P3.8 S2: quiet/whispered speech boost (design change 34, owner decision D7 = auto)
                     quiet_boost="auto", quiet_target_rms=boost.TARGET_RMS,
                     quiet_max_gain_db=boost.MAX_GAIN_DB, quiet_min_snr_db=boost.MIN_SNR_DB,
                     # P3.8 S4: link import (design change 36, owner decision D4 = on by default)
                     import_enabled=True, import_max_minutes=180, import_max_mb=1024,
                     # P3.8 S5: the text model used by Clean up (design changes 37/38). The cloud is off until
                     # the owner allows it (D3); clean up stays manual unless `cleanup_auto` is turned on (D8).
                     text_model_source="lmstudio", text_model_base_url="", text_model_name="",
                     text_model_provider_id=None, text_model_cloud_allowed=False, cleanup_auto=False,
                     translate_engine="text", translate_source="same", translate_model="",
                     # #44: the built-in's saved choice (None = the worker's default row), the switch (None =
                     # the band's default) and the context preference (None = the worker's TEXT_N_CTX)
                     builtin_model=None, unload_whisper=None, builtin_n_ctx=None,
                     # P3.8 S7: meaning search is opt-in and off by default (owner decision D2); enabling it
                     # does not start a 4-minute build — the Search page's `Build index` does (design #41d).
                     search_semantic=False, search_embed_model=EMBED_MODEL,
                     # P6: the worker for new uploads / recordings / links when none is picked (None = local default)
                     job_default_worker=None,
                     # P8.1: keep every dictation take (owner 9 Nov: on by default, with a switch)
                     dictation_history=True,
                     # P8.1 item 5: the console master switch of the streaming preview (owner 10 Nov: on)
                     dictation_live_preview=True,
                     # P4 S1: find speakers after every upload / recording / link over `speakers_min_sec` (owner 10 Nov)
                     speakers_auto=True, speakers_min_sec=60,
                     notes_auto_create=True,                       # P9: one note per finished recording
                     notes_auto_draft=True,                        # P9 auto notes (owner 16 Nov): on by default
                     note_templates=BUILTIN_TEMPLATES)             # P9.2
        for key, val in seeds.items():
            if not self.db.has_setting(key):   # stored null (= keep forever) is a real value
                self.db.set_setting(key, val)
        # APP_PASSWORD only seeds the access password while no record exists (clearing in the UI stores "",
        # which wins on later boots). An invalid value is a warning, never a crash: the container must start.
        seed = (s.app_password or "").strip()
        if seed and not self.db.has_setting("access_password"):
            try:
                self.auth.set_password(seed)
            except ValueError as exc:      # the message names the rule, never the value
                log.warning("APP_PASSWORD ignored, the app starts without an access password: %s", exc)
            else:
                log.info("access password seeded from APP_PASSWORD")

    def farfield_options(self) -> dict:
        """#70: {enhance, denoise} for the STT listeners, read per utterance from a cache, so the event loop never
        waits on SQLite. A stored `wyoming_enhance` / `wyoming_denoise` (PUT /api/settings, hidden) wins over the
        env default; update_settings() drops the cache, so a change applies to the next utterance."""
        if self._farfield is None:
            def flag(key: str, default: bool) -> bool:
                v = self.db.get_setting(key, default)
                return v if isinstance(v, bool) else default
            self._farfield = {"enhance": flag("wyoming_enhance", bool(self.settings.wyoming_enhance)),
                              "denoise": flag("wyoming_denoise", bool(self.settings.wyoming_denoise))}
        return dict(self._farfield)

    def runtime_settings(self) -> dict:
        out = {k: self.db.get_setting(k) for k in retention.WINDOWS}
        # #70: hidden switches, shown only once somebody stored one (no seed: unset follows the env default)
        out.update({k: self.db.get_setting(k) for k in ("wyoming_enhance", "wyoming_denoise") if self.db.has_setting(k)})
        out.update(model_idle_unload_min=self.db.get_setting("model_idle_unload_min", 5),
                   default_language=self.db.get_setting("default_language", "auto"),
                   filler_filter=bool(self.db.get_setting("filler_filter", True)),
                   filler_call_rule=bool(self.db.get_setting("filler_call_rule", True)),
                   echo_filter=bool(self.db.get_setting("echo_filter", True)),
                   live_default=bool(self.db.get_setting("live_default", False)),
                   live_latency=self.db.get_setting("live_latency", "balanced"),
                   final_model=self.db.get_setting("final_model", DEFAULT_MODEL),
                   live_model=self.db.get_setting("live_model", DEFAULT_MODEL),
                   # P11 MR: Parakeet routing; a stored value that is not a legal fallback reads back as the default
                   parakeet_fallback_model=self._parakeet_fallback(),
                   parakeet_min_en_prob=PARAKEET_MIN_EN_PROB,       # read-only: the English bar
                   vocabulary_on=bool(self.db.get_setting("vocabulary_on", True)),
                   vocabulary_budget_chars=self.db.get_setting("vocabulary_budget_chars", BUDGET_CHARS),
                   # P3.8 S2 quiet boost; the values are coerced by boost.options() before use
                   quiet_boost=self.db.get_setting("quiet_boost", "auto"),
                   quiet_target_rms=self.db.get_setting("quiet_target_rms", boost.TARGET_RMS),
                   quiet_max_gain_db=self.db.get_setting("quiet_max_gain_db", boost.MAX_GAIN_DB),
                   quiet_min_snr_db=self.db.get_setting("quiet_min_snr_db", boost.MIN_SNR_DB),
                   # P3.8 S4 link import; FetchManager.limits() coerces garbage back to the defaults
                   import_enabled=bool(self.db.get_setting("import_enabled", True)),
                   import_max_minutes=self.db.get_setting("import_max_minutes", 180),
                   import_max_mb=self.db.get_setting("import_max_mb", 1024),
                   # P3.8 S5 text model + clean up (validated by TextModelService.update / the API models)
                   text_model_source=self.db.get_setting("text_model_source", "lmstudio"),
                   text_model_base_url=self.db.get_setting("text_model_base_url", ""),
                   text_model_name=self.db.get_setting("text_model_name", ""),
                   text_model_provider_id=self.db.get_setting("text_model_provider_id"),
                   text_model_cloud_allowed=bool(self.db.get_setting("text_model_cloud_allowed", False)),
                   cleanup_auto=bool(self.db.get_setting("cleanup_auto", False)),
                   translate_engine=self.db.get_setting("translate_engine", "text"),
                   translate_source=self.db.get_setting("translate_source", "same"),
                   translate_model=self.db.get_setting("translate_model", ""),
                   # #44 the built-in's saved choice (validated by TextModelService.update / the API models)
                   builtin_model=self.db.get_setting("builtin_model"),
                   unload_whisper=self.db.get_setting("unload_whisper"),
                   builtin_n_ctx=self.db.get_setting("builtin_n_ctx"),
                   # P3.8 S7 meaning search (validated by EmbeddingIndex.model / PUT /api/settings)
                   search_semantic=bool(self.db.get_setting("search_semantic", False)),
                   search_embed_model=self.db.get_setting("search_embed_model", EMBED_MODEL),
                   job_default_worker=self.db.get_setting("job_default_worker"),
                   dictation_history=bool(self.db.get_setting("dictation_history", True)),
                   dictation_live_preview=bool(self.db.get_setting("dictation_live_preview", True)),
                   notes_auto_create=bool(self.db.get_setting("notes_auto_create", True)),
                   notes_auto_draft=bool(self.db.get_setting("notes_auto_draft", True)),
                   note_templates=self.db.get_setting("note_templates", BUILTIN_TEMPLATES),
                   speakers_auto=bool(self.db.get_setting("speakers_auto", True)),
                   speakers_min_sec=self.db.get_setting("speakers_min_sec", 60),
                   speakers_engine=self.speakers.engine is not None,   # read-only: models are in the image
                   voice_match_threshold=VOICE_MATCH_THRESHOLD,       # read-only (set from the S0 spike)
                   access_password_set=self.auth.password_set,
                   app_published=self.host.app_published())        # A76: "local" | "network" (read-only)
        return out

    # --- built-in text model (#44: decided by the card the worker runs on, never by the platform) ---
    def _builtin_text_block(self) -> dict | None:
        """The default worker's `/health` `text_model` block — the only source of the band and its numbers.
        None when the worker is offline or does not publish one (the card then says why, honestly)."""
        if not self.health.online:
            return None
        block = (self.health.last or {}).get("text_model")
        return block if isinstance(block, dict) else None

    def _builtin_text_state(self) -> tuple[bool, str | None]:
        """The coarse fallback for `TextModelService` when there is no block at all. The band, the model rows
        and every threshold come from the worker's own block; this only names *why* it is missing."""
        if not self.health.online:
            return False, BUILTIN_OFFLINE
        if self._builtin_text_block() is None:
            return False, BUILTIN_NO_BLOCK
        return True, None

    def _builtin_text_info(self) -> dict | None:
        """The selected built-in model, for the clean-up row and a translation's `model` label (display only)."""
        b = self.text_models.builtin()
        row = self.text_models.builtin_row(b)
        return {"installed": bool((row or {}).get("installed")), "model": (row or {}).get("label") or b.get("model"),
                "loaded": b.get("loaded")}

    async def _builtin_text_generate(self, system: str, user: str, max_tokens: int, timeout: float,
                                     model: str | None = None, unload_whisper: bool | None = None) -> str:
        return await self.pool.default_client().text_generate(
            system, user, max_tokens=max_tokens, timeout=timeout, model=model, unload_whisper=unload_whisper)

    async def _builtin_text_action(self, action: str, model_id: str | None = None) -> dict:
        """One built-in worker route (#44 stage 3). The client's own exceptions carry the worker's status and
        numbers (`WorkerStatusError`), which `TextModelService.builtin_action` passes through."""
        client = self.pool.default_client()
        if action == "download":
            return await client.text_download(model_id)
        if action == "cancel":
            return await client.text_cancel_download()
        if action == "unload":
            return await client.text_unload()
        if action == "delete":
            return await client.text_delete(model_id)
        raise ValueError(f"unknown built-in text model action: {action}")

    async def _builtin_text_context(self, n_ctx: int, model: str | None = None) -> dict:
        """#44f: push the built-in's context to the default worker (it drops a resident model, so the next
        clean-up loads at the new size). `model` (#47) is the card key whose VRAM fit the worker costs, so a row
        that cannot hold the new context is refused instead of being costed as the default one.
        `TextModelService.push_context` maps the worker's refusals."""
        return await self.pool.default_client().text_context(n_ctx, model=model)

    async def _refresh_worker_health(self) -> None:
        """Re-read the default worker's /health after a built-in action, so the route answers with the
        post-action state (a download that just started, a model that just went)."""
        await self.health.refresh()

    # --- #49: custom GGUF models from Hugging Face (the worker fetches, verifies and stores them) ---
    async def _text_custom_inspect(self, repo: str, revision: str | None = None) -> dict:
        """Resolve one repository and list its single-file GGUFs. Nothing is downloaded here; the worker's
        own payload (`repo, revision, licence, files, disk, warnings`) is forwarded as it is."""
        return await self.pool.default_client().text_custom_inspect(repo, revision=revision)

    async def _text_custom_add(self, body: dict) -> tuple[int, dict]:
        """Register one file and start its download (`licence_ack` is the required tick). `(status, body)` is
        the worker's own answer — 202 for a download that started, 200 plus a `warning` otherwise."""
        return await self.pool.default_client().text_custom_add(body)

    async def _text_custom_delete(self, model_id: str) -> dict:
        """Drop a custom entry from the list (`Remove from list`); the file is `DELETE /text/model`."""
        return await self.pool.default_client().text_custom_delete(model_id)

    def sweep_now(self) -> dict[str, list[str]]:
        swept = retention.sweep(self.store, self.runtime_settings(), data_dir=self.settings.data_dir,
                                delete_job=self.delete, publish=self.runner.publish,
                                # a dictation translation, or a speakers step still due, needs that audio
                                skip=self.runner.held_ids() | self.speakers.pending_ids())
        try:
            self.notes.purge_trash()            # P9: notes that sat in Trash for 30 days; never fails the sweep
        except Exception:                       # noqa: BLE001
            log.exception("notes: Trash purge failed")
        return swept

    def retention_preview(self, changes: dict) -> dict:
        windows = {**self.runtime_settings(), **changes}
        p = retention.plan(self.store, windows, skip=self.runner.held_ids() | self.speakers.pending_ids())
        return {"would_delete": {k: len(v) for k, v in p.items()}}

    async def update_settings(self, changes: dict) -> dict:
        changes = dict(changes)
        # Write-only access-password fields (validated by PUT /api/settings): never stored as ordinary settings.
        if "access_password" in changes:
            self.auth.set_password(changes.pop("access_password"))
            log.info("access password set")
        if changes.pop("access_password_clear", False):
            self.auth.clear_password()
            log.info("access password cleared")
        for k, v in changes.items():
            self.db.set_setting(k, v)
        if "wyoming_enhance" in changes or "wyoming_denoise" in changes:
            self._farfield = None
            self.farfield_options()          # refilled now, so the listeners never read SQLite on the event loop
        if "model_idle_unload_min" in changes:
            await self.health.sync_idle_setting()
        if any(k in changes for k in retention.WINDOWS):
            self.sweep_now()   # immediate sweep after a settings change
        if "search_embed_model" in changes:
            # a new model means a new vector space: unload the old one, and let the status show 0 chunks until
            # the console rebuilds (the rows carry their model, so search never mixes the two)
            self.embeddings.forget_embedder()
        return self.runtime_settings()

    # --- ingestion ---
    def _validate(self, language: str | None, prompt: str | None) -> tuple[str, str]:
        language = (language or self.runtime_settings()["default_language"]).strip().lower()
        if language not in LANGS:
            raise IngestError(422, "language must be one of ar, en, auto")
        prompt = (prompt or "").strip()
        if len(prompt) > MAX_PROMPT:
            raise IngestError(422, f"prompt must be at most {MAX_PROMPT} characters")
        return language, prompt

    def _task(self, task: str | None) -> str:
        """P8: 'transcribe' (default) or 'translate' (Whisper's translate task -> English); 422 otherwise."""
        task = (task or TASK_TRANSCRIBE).strip().lower()
        if task not in TASKS:
            raise IngestError(422, f"task must be one of {', '.join(TASKS)}")
        return task

    def _check_note(self, note_id: str | None) -> None:
        """P9: a job started into a note needs a live one (404 `note_not_found`, 409 `note_in_trash`)."""
        if note_id is None:
            return
        try:
            self.notes.check_target(note_id)
        except NoteError as e:
            raise IngestError(e.status, str(e), e.code) from e

    def _assert_can_ingest(self) -> None:
        """change 43 (clear all history): no new job while the archive is being deleted — 503.

        One helper for every entry point this stage owns (`POST /api/jobs`, the link import, `/v1` and
        `/openai/v1` audio, MCP `transcribe`, `retry`), so a second tab or an API client cannot slip a job into
        an archive that is going away. Live sessions create no job and keep working (their PCM is skipped by the
        clear). An A/B compare run creates its row in `variants.py`, which is outside this stage: it is caught by
        the engine's own re-check before the job rows go (the run ends `failed` instead of deleting it).
        """
        if self.history.deleting:
            raise IngestError(503, CLEARING_MESSAGE)

    def _parakeet_fallback(self) -> str:
        try:
            return check_fallback(self.db.get_setting("parakeet_fallback_model", DEFAULT_FALLBACK), allow_cohere=True)
        except ModelInvalid:
            return DEFAULT_FALLBACK

    def check_model(self, model, source: str | None = None) -> str:
        """A per-job model (422 if unknown); none = the final_model setting. A console job (upload / record / link)
        may also name the Arabic-dialect Turbo (#68); /v1, MCP and the other sources may not."""
        try:
            final = self.runtime_settings()["final_model"]       # Cohere as Final applies to console jobs only
            ok = source in CLOUD_SOURCES or source == "api"      # /v1 ("api") names Cohere / turbo-ar explicitly only
            return check_model(model, final if source in CLOUD_SOURCES else job_default(final),
                               allow_ar=ok, allow_cohere=ok)
        except ModelInvalid as e:
            raise IngestError(422, str(e)) from e

    @staticmethod
    def check_arabic_model(model: str, language: str, task: str) -> tuple[str, str | None]:
        """#68: the dialect Turbo reads Arabic only and does not translate. Returns the language the job stores and its
        `language_source` hint: Auto becomes `ar` with source `model` (owner 8 Nov, no detection); `en` -> 422
        `language_unsupported`; a translation -> 422 `task_unsupported` (never a silent swap to Large-v3)."""
        if model != TURBO_AR:
            return language, None
        if task == TASK_TRANSLATE:
            raise IngestError(422, turbo_ar_translate_message(), "task_unsupported")
        if language == "auto":
            return "ar", "model"
        if language != "ar":
            raise IngestError(422, arabic_only_message(), "language_unsupported")
        return language, None

    async def check_installed(self, model: str, worker_id: str | None, task: str = TASK_TRANSCRIBE,
                              language: str | None = None, explicit: bool = True,
                              source: str = "upload") -> None:
        """409 when the target worker says this model isn't downloaded (unknown = let it queue). Covers native
        workers and model-managing openai_compatible workers (our CUDA worker). A translation checks the model it
        will really run on (Large-v3 for Turbo, owner 29 Oct) and says why when that one is missing.
        `explicit` False (Cohere came from Final): a worker without it runs Large-v3 (the runner adds the note)."""
        run_model, note = for_task(model, task)
        row = self.pool.target(worker_id)
        if row is None or is_cloud(row):              # a cloud worker has no model list to check (P6)
            return
        await self.pool.probe(row)                    # discovers whether this worker manages models
        row = self.workers.row(row["id"]) or row
        if run_model == COHERE and not explicit and not supports(row, COHERE):
            run_model = model = TRANSLATE_MODEL       # shortcut: Large-v3 missing too -> its 409, no Turbo fallback
        if run_model in (TURBO_AR, COHERE) and not supports(row, run_model):
            # #68/#93: only a worker that lists the row (the CUDA worker; a Mac's native worker for turbo-ar) has it
            raise IngestError(422, f"{DISPLAY[run_model]} isn't available on {row['name']}: this worker doesn't offer "
                                   "it; pick another worker or model", "model_unsupported")
        if run_model == COHERE and language in (None, "auto") and await self.pool.model_installed(
                row, worker_id_for(row, DEFAULT_MODEL)) is False:     # Cohere outputs no language: Turbo detects it
            raise IngestError(409, f"Cohere uses {DISPLAY[DEFAULT_MODEL]} to pick the language; download "
                                   f"{DISPLAY[DEFAULT_MODEL]} or set the language", "model_not_installed")
        if run_model == PARAKEET and language not in (None, "auto", "en"):
            # Review W2: a chosen non-English language runs on the fallback Whisper, so that one must be there too
            # (Auto / English do not need it: Auto then runs Parakeet unchecked, with a note on the job)
            # shortcut: short chunks (-> Turbo) and out-of-14 languages (-> Large-v3) are not pre-checked, a missing one
            # fails the chunk at run time; pre-check them if that surprises users
            fb = self._parakeet_fallback()
            if fb == COHERE and source not in AUTO_RESTRICTED_SOURCES:
                fb = job_default(fb)                  # mirrors the runner: only console jobs use the Cohere fallback
            if fb == COHERE and not supports(row, COHERE):
                fb = TRANSLATE_MODEL                  # mirrors the runner: no Cohere on this worker -> Large-v3
            if await self.pool.model_installed(row, worker_id_for(row, fb)) is False:
                raise IngestError(409, f"{DISPLAY[fb]} isn't downloaded on {row['name']} (it reads this language; "
                                       f"{DISPLAY[PARAKEET]} is English only); download it in System → Models",
                                  "model_not_installed")
        if await self.pool.model_installed(row, worker_id_for(row, run_model)) is False:
            if note or task == TASK_TRANSLATE:
                raise IngestError(409, translate_missing(row["name"]), "model_not_installed")
            raise IngestError(409, f"{DISPLAY[model]} isn't downloaded on {row['name']}; download it in System → Models",
                              "model_not_installed")

    def check_worker(self, worker_id: str | None, *, source: str = "upload", model: str | None = None,
                     task: str = TASK_TRANSCRIBE, apply_default: bool = True, model_explicit: bool = True) -> str | None:
        """Validate an optional per-job worker choice (422 if unknown or disabled). With none picked, a console job
        (upload / record / link) uses the `job_default_worker` setting (P6); the other sources never do. A cloud
        worker (audio leaves this machine) is refused for Parakeet, for a translation and for every other source,
        and needs a working key (409 `cloud_no_key` / `cloud_auth`). `model_explicit` False = the request named no model
        (the console's `final_model` is then not applied to a cloud worker, which uses its own model)."""
        if not worker_id:
            return self._job_default_worker(source, model, task, model_explicit) if apply_default else None
        r = self.workers.row(worker_id)
        if r is None or not r["enabled"]:
            raise IngestError(422, f"unknown or disabled worker: {worker_id}")
        self._check_cloud(r, source, model, task, model_explicit)
        return worker_id

    def _cloud_model(self, worker_id: str | None, explicit) -> str | None:
        """The model key a job gets: the request's, else `final_model` for a local worker; a cloud worker runs its
        own model, so the job just records the default key (never `final_model`, which may be Parakeet)."""
        if not explicit and worker_id and is_cloud(self.workers.row(worker_id)):
            return DEFAULT_MODEL
        return None

    def _check_cloud(self, r: dict, source: str, model: str | None, task: str, model_explicit: bool = True) -> None:
        if not is_cloud(r):
            return
        if source not in CLOUD_SOURCES:
            raise IngestError(422, f"{r['name']} is a cloud worker: {source} jobs always run on a local worker",
                              "cloud_not_allowed")
        if model == PARAKEET and model_explicit:
            raise IngestError(422, f"{DISPLAY[PARAKEET]} runs locally: pick a local worker, or Whisper for the cloud",
                              "cloud_not_allowed")
        if model == TURBO_AR or (model == COHERE and model_explicit):
            raise IngestError(422, f"{DISPLAY[model]} runs locally: pick a local worker, or Whisper for the cloud",
                              "cloud_not_allowed")
        if task == TASK_TRANSLATE:
            raise IngestError(422, "translate runs locally: pick a local worker", "cloud_not_allowed")
        if not r.get("token"):
            raise IngestError(409, f"{r['name']} has no API key: add one in System → Workers", "cloud_no_key")
        if status_for(r["id"]).auth_failed:      # the provider rejected the key (a job or a Test saw it)
            raise IngestError(409, f"{r['name']}'s API key was rejected: update it in System → Workers", "cloud_auth")

    def _job_default_worker(self, source: str, model: str | None, task: str, model_explicit: bool = True) -> str | None:
        """The `job_default_worker` setting for a console job, else None (= the local default). A stale value (the
        worker was deleted or disabled) and a job the cloud can't take (Parakeet, translate) stay local."""
        wid = self.db.get_setting("job_default_worker")
        if not wid or source not in CLOUD_SOURCES:
            return None
        r = self.workers.row(wid)
        if r is None or not r["enabled"]:
            return None
        if is_cloud(r) and ((model == PARAKEET and model_explicit) or model == TURBO_AR or (model == COHERE and model_explicit)
                              or task == TASK_TRANSLATE):
            return None
        self._check_cloud(r, source, model, task, model_explicit)
        return wid

    async def _register(self, *, job_id: str, dest: str, ext: str, filename: str, source: str, size: int,
                        language: str, prompt: str, recorded_at: str | None, worker_id: str | None = None,
                        channels: int = 1, marks: list[dict] | None = None, model: str | None = None,
                        vocabulary: bool = True, task: str = TASK_TRANSCRIBE, language_source: str | None = None,
                        failed: tuple[str, str] | None = None, speakers: dict | None = None,
                        note_id: str | None = None, model_explicit: bool = False, translate_after: bool = False) -> dict:
        """`model_explicit`: the request named the model (a default Cohere is swapped under 4 s). `speakers` (P4): the upload form's own request (speakers.parse_upload_fields); `failed=(error, code)` (P8.1): the take is kept as a failed job with its audio (a dictation while the
        worker is offline) and never queued."""
        try:
            duration = await probe_duration(dest)
        except DecodeError as e:
            remove_file(dest)
            # ffprobe names the internal /data path; show the user's file name instead
            raise IngestError(415, f"not a decodable audio/video file: {str(e).replace(dest, filename)}")
        if channels == 2 and await probe_channels(dest) < 2:
            remove_file(dest)
            raise IngestError(422, "channels=2 needs a stereo recording (L = you, R = others)")
        self.store.create(job_id=job_id, filename=filename, source=source, size_bytes=size, channels=channels,
                          audio_sec=round(duration, 3) or None, language_req=language, prompt=prompt,
                          audio_path=dest, audio_mime=EXT_MIME.get(ext, "application/octet-stream"),
                          recorded_at=recorded_at, worker_req=worker_id, marks=marks,
                          model_req=model or self.runtime_settings()["final_model"], vocabulary=vocabulary,
                          task=task, language_source=language_source, status="failed" if failed else "queued",
                          note_id=note_id, model_explicit=model_explicit, translate_after=translate_after)
        self.speakers.init_job(job_id, speakers)
        if failed:
            self.store.update(job_id, error=failed[0], error_code=failed[1], finished_at=now_iso())
            return self.runner.publish(job_id)
        self.runner.notify()
        return self.runner.publish(job_id)

    async def receive(self, request, extra_files: tuple[str, ...] = ()) -> ParsedUpload:
        """Stream a multipart upload to disk (limits and free-space checks while streaming)."""
        try:
            return await receive_upload(request, self.uploads, self.settings.max_upload_mb * 1024 * 1024,
                                        extra_files=extra_files)
        except UploadError as e:
            raise IngestError(e.status, str(e)) from e

    async def merge_others(self, up: ParsedUpload, channels) -> None:
        """P5 `file_others`: the mono `file` (L = You) and the mono `file_others` (R = Others) become one stereo
        FLAC at `up.path`, so the job is an ordinary two-channel one. Raises IngestError 422 for a mismatch."""
        others = up.extra.pop("file_others")[0]
        merged = up.path + ".merged"
        try:
            if str(channels) != "2":
                raise IngestError(422, "file_others needs channels=2")
            if await probe_channels(up.path) != 1 or await probe_channels(others) != 1:
                raise IngestError(422, "file and file_others must both be mono recordings")
            try:
                secs = max(await probe_duration(up.path), await probe_duration(others))
                await merge_mono(up.path, others, merged, secs)
            except DecodeError as e:
                raise IngestError(415, f"not a decodable audio file: {e}") from e
            os.replace(merged, up.path)
            up.filename, up.content_type = os.path.splitext(up.filename or "recording")[0] + ".flac", "audio/flac"
            up.size = os.path.getsize(up.path)
        finally:
            remove_file(others)
            remove_file(merged)

    async def ingest_upload(self, up: ParsedUpload, *, language: str | None, prompt: str | None,
                            source: str, worker_id: str | None = None, channels=1, marks=None,
                            model=None, vocabulary: bool = True, task: str = TASK_TRANSCRIBE,
                            display_name: str | None = None, failed: tuple[str, str] | None = None,
                            speakers: dict | None = None, note_id: str | None = None,
                            recorded_at: str | None = None) -> dict:
        """`recorded_at` (P5): when the recording started, UTC, validated by the route. `note_id` (P9 S8): the new job becomes a part of that note, checked before any audio is stored.
        `vocabulary=False` for /v1 and /openai/v1: an API client keeps its own prompt (P3.8 D5).
        `task='translate'` for /v1/audio/translations: Whisper translates the speech to English (P8).
        P8.1: `display_name` is the job's file name when it is not the upload's (a dictation take); `failed=(error,
        code)` stores the audio as a failed job without choosing a worker (the worker is offline)."""
        try:
            self._assert_can_ingest()          # change 43: 503 while the history is being cleared
            self._check_note(note_id)
            language, prompt = self._validate(language, prompt)
            task = self._task(task)
            translate_after = False
            asked = bool(model)               # P6: a cloud worker with no model asked for never gets `final_model`
            model = self.check_model(model, source)
            language, lang_source = self.check_arabic_model(model, language, task)     # #68
            try:
                marks = parse_marks(marks)
            except MarksInvalid as e:
                raise IngestError(422, str(e)) from e
            if str(channels) not in ("1", "2"):
                raise IngestError(422, "channels must be 1 or 2")
            channels = int(channels)
            if failed is None:
                worker_id = self.check_worker(worker_id, source=source, model=model, task=task, model_explicit=asked)
                model = self._cloud_model(worker_id, asked) or model
                if task == TASK_TRANSLATE and self.runtime_settings()["translate_engine"] == "text":
                    task, translate_after = TASK_TRANSCRIBE, True     # transcribe now, the text model translates after
                await self.check_installed(model, worker_id, task, language, asked, source)
            filename = up.filename or "recording"
            ext = pick_extension(filename, up.content_type)
            if ext is None:
                raise IngestError(415, UNSUPPORTED)
        except IngestError:
            remove_file(up.path)
            raise
        job_id = ulid()
        dest = os.path.join(self.uploads, f"{job_id}.{ext}")
        os.replace(up.path, dest)
        return await self._register(job_id=job_id, dest=dest, ext=ext, filename=display_name or filename,
                                    source=source, size=up.size, language=language, prompt=prompt, recorded_at=recorded_at,
                                    worker_id=worker_id, channels=channels, marks=marks, model=model,
                                    vocabulary=vocabulary, task=task, language_source=lang_source, failed=failed,
                                    speakers=speakers, note_id=note_id, model_explicit=asked,
                                    translate_after=translate_after)

    async def ingest_path(self, real_path: str, *, language: str | None, prompt: str | None,
                          source: str = "mcp", worker_id: str | None = None, model: str | None = None,
                          vocabulary: bool = True) -> dict:
        """`real_path` must already be validated by paths.resolve_allowed. The file is copied so retention
        and re-play behave the same as for uploads."""
        self._assert_can_ingest()              # change 43: before the copy, so no orphan file is left behind
        language, prompt = self._validate(language, prompt)
        asked = bool(model)
        model = self.check_model(model)
        worker_id = self.check_worker(worker_id, source=source, model=model, model_explicit=asked)
        model = self._cloud_model(worker_id, asked) or model
        await self.check_installed(model, worker_id, language=language, source=source)
        filename = os.path.basename(real_path)
        ext = pick_extension(filename, None)
        if ext is None:
            raise IngestError(415, UNSUPPORTED)
        st = os.stat(real_path)
        if st.st_size > self.settings.max_upload_mb * 1024 * 1024:
            raise IngestError(413, f"file is larger than {self.settings.max_upload_mb} MB")
        try:
            check_free_space(self.uploads, st.st_size)
        except UploadError as e:
            raise IngestError(e.status, str(e)) from e
        job_id = ulid()
        dest = os.path.join(self.uploads, f"{job_id}.{ext}")
        await asyncio.to_thread(shutil.copyfile, real_path, dest)
        recorded = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds").replace(
            "+00:00", "Z")
        return await self._register(job_id=job_id, dest=dest, ext=ext, filename=filename, source=source,
                                    size=st.st_size, language=language, prompt=prompt, recorded_at=recorded,
                                    worker_id=worker_id, model=model, vocabulary=vocabulary)

    # --- link import (P3.8 S4) ---
    async def create_link_job(self, *, url: str, language: str | None = None, prompt: str | None = None,
                              model: str | None = None, worker_id: str | None = None,
                              apply_default: bool = True, note_id: str | None = None,
                              model_explicit: bool | None = None) -> dict:
        """POST /api/jobs/from-url: validate everything, then start the fetch as a `fetching` job."""
        self._assert_can_ingest()              # change 43: before any URL lookup, 503 while a clear is running
        self._check_note(note_id)
        if not self.runtime_settings()["import_enabled"]:
            raise LinkError(403, "disabled", DISABLED_MESSAGE)
        language, prompt = self._validate(language, prompt)
        asked = bool(model) if model_explicit is None else model_explicit      # a retry passes the original's flag
        model = self.check_model(model, "link")
        language, lang_source = self.check_arabic_model(model, language, TASK_TRANSCRIBE)     # #68
        worker_id = self.check_worker(worker_id, source="link", model=model, apply_default=apply_default,
                                      model_explicit=asked)
        model = self._cloud_model(worker_id, asked) or model
        await self.check_installed(model, worker_id, language=language, explicit=asked, source="link")      # don't fetch 1 GB for a model that isn't there
        url = await self.fetch.check_url(url)             # SSRF guard (scheme, addresses, redirects)
        return self.fetch.start(url=url, language=language, prompt=prompt, model=model, worker_id=worker_id,
                                language_source=lang_source, note_id=note_id, model_explicit=asked)

    async def import_fetched(self, job_id: str, path: str, filename: str, size: int, duration: float) -> dict | None:
        """FetchManager handoff: move the download into uploads and queue it like a dropped file."""
        row = self.store.row(job_id)
        if row is None or row["status"] != "fetching":
            remove_file(path)                             # cancelled or deleted while the bytes arrived
            return None
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "m4a"
        dest = os.path.join(self.uploads, f"{job_id}.{ext}")
        os.replace(path, dest)
        self.store.update(job_id, filename=filename, size_bytes=size, audio_sec=round(duration, 3) or None,
                          audio_path=dest, audio_mime=EXT_MIME.get(ext, "application/octet-stream"),
                          audio_available=1, status="queued", fetch_status="done", fetch_progress=1,
                          fetch_bytes=size, fetch_total=size, error=None, eta_sec=None)
        self.runner.notify()
        return self.runner.publish(job_id)

    def cancel(self, job_id: str) -> dict | None:
        """Cancel a job: a link fetch kills its child and drops the temp dir; queued/running as before."""
        row = self.store.row(job_id)
        if row is None:
            return None
        if row["status"] == "fetching":
            return self.fetch.cancel(job_id)
        return self.runner.cancel(job_id)

    @staticmethod
    def _retry_model(r) -> str | None:
        """The model a re-run asks for: what the job really ran on, except for Parakeet — a job that asked for it and
        was answered by the fallback (not English) must keep asking, or "Re-run as English" could never use it."""
        if r["model_req"] == PARAKEET or r["cloud_provider"]:     # a cloud job's `model` is the provider's name
            return r["model_req"]
        return r["model"] or r["model_req"]

    def _retry_worker(self, r, worker_id: str | None) -> str | None:
        """The worker a re-run asks for: the one given ("Run on This Mac" after a cloud failure, P6), else the
        original's while it still exists. Checked like a new job (a cloud worker needs its key, no Parakeet)."""
        model, task = self._retry_model(r), r["task"] or TASK_TRANSCRIBE
        if worker_id:
            return self.check_worker(worker_id, source=r["source"], model=model, task=task)
        row = self.workers.row(r["worker_req"])
        if row is None:
            return None
        self._check_cloud(row, r["source"], model, task)
        return row["id"]

    async def check_rerun(self, r, model: str, worker_id: str | None, language: str | None, task: str) -> str:
        """P8.1: the Compare checks for a re-run of a job's audio on `model` (the key it returns): 422 `bad_model`,
        409 `task_unsupported` / `language_unsupported` / `english_only` (the language is the request's, else what
        the recording was detected as) and 409 `model_not_installed` on the target worker."""
        try:
            final = self.runtime_settings()["final_model"]
            cloud_src = r["source"] in CLOUD_SOURCES                           # a dictation take never gets Cohere
            model = check_model(model, final if cloud_src else job_default(final), allow_ar=True,
                                allow_cohere=cloud_src)
        except ModelInvalid as e:
            raise IngestError(422, str(e), "bad_model") from e
        if model == TURBO_AR and task == TASK_TRANSLATE:
            raise IngestError(409, turbo_ar_translate_message(), "task_unsupported")
        langs = LANGUAGES.get(model)
        known = language if language in ("ar", "en") else r["language_detected"]
        if langs and (known or model != COHERE) and known not in langs:     # Cohere: unknown language may run
            if model == COHERE:
                raise IngestError(409, cohere_languages_message(known), "language_unsupported")
            if model == TURBO_AR:
                raise IngestError(409, arabic_only_message(), "language_unsupported")
            raise IngestError(409, english_only_message() if known else english_only_unknown_message(), "english_only")
        await self.check_installed(model, worker_id, task, language, source=r["source"])
        return model

    async def retry(self, job_id: str, language: str | None = None, worker_id: str | None = None,
                    model: str | None = None, task: str | None = None) -> dict:
        """A new job from the same audio. `language` ("ar" | "en" | "auto", BUG-10) overrides the original's
        language request — "Re-run as Arabic" after a wrong Auto detection; omitted = the original's.
        `worker_id` (P6) runs it on another worker: "Run on This Mac" after a cloud job failed.
        P8.1: `model` re-runs it on another model (checked like Compare); `task` ("transcribe") forces the task
        (a dictation translate entry is re-transcribed first, then translated)."""
        self._assert_can_ingest()              # change 43: a retry creates a new job, so it waits for the clear
        if language is not None and language not in LANGS:
            raise IngestError(422, "language must be one of ar, en, auto")
        r = self.store.row(job_id)
        if r is None:
            raise IngestError(404, "job not found")
        replaces = False
        if r["status"] not in ("done", "failed", "cancelled"):
            # P6 "Run on This Mac": a job QUEUED on a cloud worker (e.g. behind a rate limit) can be re-run on a local
            # worker in one step: the new job is created, then the waiting cloud one is cancelled. Never a cloud id.
            waiting_on_cloud = r["status"] == "queued" and is_cloud(self.workers.row(r["worker_req"]))
            if not (worker_id and waiting_on_cloud):
                raise IngestError(409, "job is still queued or running")
            if is_cloud(self.workers.row(worker_id)):
                raise IngestError(422, "a job waiting on a cloud worker can only be moved to a local worker",
                                  "cloud_not_allowed")
            replaces = True
        target = self._retry_worker(r, worker_id)
        # a console translation that failed keeps translate_after=1 (audio_translate.translate_job): Retry
        # translates again, with whatever Translate with says now, unless the caller named a task
        task = self._task(task) if task else (TASK_TRANSLATE if r["translate_after"] else r["task"] or TASK_TRANSCRIBE)
        translate_after = self.runtime_settings()["translate_engine"] == "text" and task == TASK_TRANSLATE
        if translate_after:
            task = TASK_TRANSCRIBE             # Translate with = Text model: transcribe now, translate after
        if model:
            model = await self.check_rerun(r, model, target, language or r["language_req"], task)
        asked_model = model or self._retry_model(r)
        if not r["audio_available"] or not r["audio_path"] or not os.path.exists(r["audio_path"]):
            # P3.8 S4: a link job that never got its audio is fetched again from its URL.
            if r["source"] == "link" and r["source_url"]:
                made = await self.create_link_job(url=r["source_url"], language=language or r["language_req"],
                                                  prompt=r["prompt"], model=asked_model,
                                                  worker_id=target, apply_default=False,    # the original's choice
                                                  model_explicit=bool(model) or bool(r["model_explicit"]))
                if replaces:                                # the waiting cloud job stops here too
                    self.runner.cancel(job_id)
                    self.runner.drop_pcm(job_id, r["channels"] or 1)
                return made
            raise IngestError(409, "audio is no longer available (deleted by retention)")
        new_id = ulid()
        ext = os.path.splitext(r["audio_path"])[1]
        dest = os.path.join(self.uploads, new_id + ext)
        try:
            os.link(r["audio_path"], dest)
        except OSError:
            shutil.copyfile(r["audio_path"], dest)
        new_lang, lang_source = language or r["language_req"], None
        if asked_model == TURBO_AR:                      # #68: still Arabic only; Auto means Arabic by the model
            new_lang, lang_source = self.check_arabic_model(TURBO_AR, new_lang, task)
            if not language and r["language_source"] == "model":
                lang_source = "model"
        self.store.create(job_id=new_id, filename=r["filename"], source=r["source"], size_bytes=r["size_bytes"],
                          audio_sec=r["audio_sec"], language_req=new_lang, prompt=r["prompt"],
                          audio_path=dest, audio_mime=r["audio_mime"], recorded_at=r["recorded_at"],
                          worker_req=target,
                          channels=r["channels"] or 1, marks=self.store.marks(job_id),
                          model_req=asked_model, vocabulary=bool(r["vocabulary"]),
                          task=task, language_source=lang_source,
                          model_explicit=bool(model) or bool(r["model_explicit"]), translate_after=translate_after)
        if replaces:
            self.runner.cancel(job_id)                  # the cloud job stops waiting (its kept answers are dropped)
            self.runner.drop_pcm(job_id, r["channels"] or 1)
        self.runner.notify()
        return self.runner.publish(new_id)

    async def whisper_translate(self, job_id: str, language: str | None = None) -> dict:
        """The dictation translation's backup (owner 29 Oct): Whisper Large-v3 translates the audio of a finished
        /v1 transcription job (the text model was off, cloud, failed, slow or refused). A hidden child job
        (`parent_id`, source 'translate') on the same worker, queued at the take's own `created_at` so it runs next,
        language fixed to what was detected. 409 `model_not_installed` when Large-v3 isn't downloaded there, 409
        `model_not_switchable` when the worker serves its own model (a plain OpenAI-compatible server)."""
        self._assert_can_ingest()
        r = self.store.row(job_id)
        if r is None:
            raise IngestError(404, "job not found")
        if not r["audio_available"] or not r["audio_path"] or not os.path.exists(r["audio_path"]):
            raise IngestError(409, "audio is no longer available", "audio_gone")
        worker_id = r["worker_id"] if self.workers.row(r["worker_id"]) else None
        if is_cloud(self.workers.row(worker_id)):
            worker_id = None                   # P6: a translation runs locally, never on the cloud worker
        row = self.pool.target(worker_id)
        if row is not None:
            await self.pool.probe(row)
            row = self.workers.row(row["id"]) or row
            if worker_id_for(row, TRANSLATE_MODEL) is None:
                raise IngestError(409, f"Translating into English needs {DISPLAY[TRANSLATE_MODEL]}, and {row['name']} "
                                       "serves its own model, which the app can't switch; pick a local text model "
                                       "in System → Text model", "model_not_switchable")
        await self.check_installed(TRANSLATE_MODEL, worker_id, TASK_TRANSLATE)
        new_id = ulid()
        dest = os.path.join(self.uploads, new_id + os.path.splitext(r["audio_path"])[1])
        try:
            os.link(r["audio_path"], dest)
        except OSError:
            shutil.copyfile(r["audio_path"], dest)
        lang = language or (r["language_detected"] if r["language_detected"] in ("ar", "en") else "auto")  # BUG-1
        self.store.create(job_id=new_id, filename=r["filename"], source="translate", size_bytes=r["size_bytes"],
                          audio_sec=r["audio_sec"], language_req=lang, prompt=r["prompt"], audio_path=dest,
                          audio_mime=r["audio_mime"], recorded_at=r["recorded_at"], worker_req=worker_id,
                          channels=r["channels"] or 1, model_req=TRANSLATE_MODEL, vocabulary=bool(r["vocabulary"]),
                          task=TASK_TRANSLATE, parent_id=job_id, created_at=r["created_at"])
        self.runner.notify()
        return self.runner.publish(new_id)

    def delete(self, job_id: str) -> bool:
        r = self.store.row(job_id)
        if r is None:
            return False
        # A/B compare runs (variants cascade) and a dictation translation's hidden Large-v3 backup
        for run in self.db.all("SELECT * FROM jobs WHERE parent_id=?", (job_id,)):
            self.variants._remove_run(run)
        self.runner.forget(job_id)
        self.fetch.forget(job_id)
        self.cleanup.forget(job_id)
        self.docs.remove(job_id)
        self.search.delete_job(job_id)                                   # also the retention funnel
        retention.safe_remove(r["audio_path"], self.settings.data_dir)   # never MCP source paths
        self.dictations.delete_for_job(job_id)     # P8.1: the entry first, so the `dictations` topic hears of it
        self.store.delete(job_id)
        self.broker.publish("job_deleted", {"id": job_id})
        return True

    async def refilter(self, job_id: str) -> dict:
        self._refiltering.add(job_id)       # speaker apply/realign keep the line idx still while this runs
        try:
            return await self._refilter(job_id)
        finally:
            self._refiltering.discard(job_id)

    def _lines_busy(self, job_id: str) -> bool:
        """A refilter or a clean-up holds this job's line idx across awaits: speakers must not renumber now."""
        r = self.store.row(job_id)
        return job_id in self._refiltering or (r is not None and r["cleanup_status"] == "running")

    async def _refilter(self, job_id: str) -> dict:
        """Re-apply the current filter rules to the stored segments (no re-transcription). Only the
        filtered/filter_reason flags change; text and timestamps are untouched."""
        from collections import Counter

        from .audio import SAMPLE_RATE, decode_to_pcm
        from .channels import rms_per_second, split_stereo
        from .echo import echo_idx
        from .fillers import apply_filters
        r = self.store.row(job_id)
        if r is None:
            raise IngestError(404, "job not found")
        if r["status"] != "done":
            raise IngestError(409, "only finished jobs can be refiltered")
        segs = self.store.segments(job_id, include_filtered=True)
        channels = r["channels"] or 1
        lanes = self.runner.lanes(f"refilter-{job_id}", channels)
        bounds = self.runner._stored_bounds(r, self.runner.lanes(job_id, channels)) or []
        ends = {sp: [b / SAMPLE_RATE for b in bl[1:]] for (sp, _), bl in zip(lanes, bounds)}
        settings = self.runtime_settings()

        def judge(rms: dict) -> list[dict]:       # every segment with the current non-echo rules applied
            out = []
            for s in segs:
                sp = s.get("speaker") if channels == 2 else None
                chunk_end = s.get("chunk_end") or next((e for e in ends.get(sp, []) if e > s["start"]), None)
                out.append(apply_filters([s], chunk_end=chunk_end, rms=rms.get(sp), stereo=channels == 2,
                                         filler_on=settings["filler_filter"],
                                         call_rule_on=settings["filler_call_rule"])[0])
            return out

        rms: dict = {}
        judged: list[dict] = []
        found: set[int] | None = None
        echo: set[int] = set()
        stored_echo = {s["idx"] for s in segs if s["filter_reason"] == "echo"}
        if r["audio_available"] and r["audio_path"] and os.path.exists(r["audio_path"]):
            try:
                if channels == 2:
                    await split_stereo(r["audio_path"], lanes[0][1], lanes[1][1])
                else:
                    await decode_to_pcm(r["audio_path"], lanes[0][1])
                for sp, pth in lanes:
                    rms[sp] = await asyncio.to_thread(rms_per_second, pth)
                judged = judge(rms)
                if channels == 2:
                    try:
                        found = await asyncio.to_thread(echo_idx, judged, lanes[0][1], lanes[1][1])
                        echo = found if settings["echo_filter"] else set()     # detected either way, hidden when on
                    except Exception:      # a bad lane must not fail the refilter: the stored verdicts stand
                        log.warning("refilter %s: echo detection failed, keeping the stored echo lines", job_id,
                                    exc_info=True)
                        echo = stored_echo if settings["echo_filter"] else set()
            finally:
                for _, pth in lanes:
                    remove_file(pth)
        elif settings["echo_filter"]:           # no audio to judge again: a stored echo verdict stands
            echo = stored_echo
        if found is not None:
            self.store.update(job_id, echo_found=len(found))
        flags, removed, restored = [], [], []
        for s, new in zip(segs, judged or judge(rms)):
            if echo and s["idx"] in echo and not new["filtered"]:
                new = {**new, "filtered": True, "filter_reason": "echo"}
            flags.append((s["idx"], new["filtered"], new["filter_reason"]))
            if new["filtered"] and not s["filtered"]:
                removed.append({k: new[k] for k in ("idx", "start", "end", "speaker", "text", "filter_reason")})
            elif s["filtered"] and not new["filtered"]:
                restored.append({k: s[k] for k in ("idx", "start", "end", "speaker", "text")})
        before = {"kept": sum(not s["filtered"] for s in segs), "filtered": sum(s["filtered"] for s in segs)}
        self.store.set_filter_flags(job_id, flags)
        # the filtered flags in segments_fts changed; a big job is rewritten in a thread, not on the loop
        await asyncio.to_thread(self.search.index_job, job_id)
        after_segs = self.store.segments(job_id, include_filtered=True)
        after = {"kept": sum(not s["filtered"] for s in after_segs), "filtered": sum(s["filtered"] for s in after_segs),
                 "by_reason": dict(Counter(s["filter_reason"] for s in after_segs if s["filtered"]))}
        log.info("refilter %s: kept %d -> %d, %d newly filtered, %d restored", job_id, before["kept"], after["kept"],
                 len(removed), len(restored))
        # #46d/#46g: lines the copy never covered are shown again, so its alignment no longer explains the
        # transcript. Only `restored` does this — hiding lines leaves the copy's own lines where they were.
        if restored:
            self.cleanup.mark_stale(job_id, "filter", count=len(restored))
        self.runner.publish(job_id)
        self.broker.publish("segments", {"job_id": job_id, "segments": self.store.segments(job_id)})
        return {"job_id": job_id, "before": before, "after": after, "removed": removed, "restored": restored,
                "rms_used": bool(rms)}

    async def worker_online(self) -> bool:
        """At least one enabled worker is ready (the OpenAI endpoints use the default + fallback)."""
        return await self.pool.ready_count(force=True) > 0

    async def cancel_download(self, worker_id: str) -> dict:
        return await self.start_download(worker_id, None, cancel=True)

    async def start_download(self, worker_id: str, model_id: str | None, cancel: bool = False,
                             convert: bool = False) -> dict:
        r = self.workers.row(worker_id)
        if r is None:
            raise IngestError(404, "worker not found")
        if r["kind"] != "native":
            await self.pool.probe(r)                  # capability comes from the worker's /health `models`
            r = self.workers.row(worker_id) or r
            if not models_capable(r):
                raise IngestError(409, "model download is only available for native workers and workers that "
                                       "manage models (our GPU worker)")
        try:
            client = self.pool.client(r)
            if convert and not model_id:
                raise IngestError(422, "model_id is required to convert a download")
            res = await (client.cancel_download() if cancel else
                         client.convert(model_id) if convert else client.download(model_id))
        except WorkerBusy as e:                 # worker 409: already running / nothing to cancel
            raise IngestError(409, str(e)) from e
        except WorkerError as e:
            msg = str(e)
            status = 403 if "worker 403" in msg else 409 if "worker 409" in msg else 502
            raise IngestError(status, msg) from e
        self.pool.forget_probe(worker_id)
        if r["is_default"]:
            await self.health.refresh()
            self.health.publish()
        return res

    async def unload_model(self, worker_id: str, model_id: str) -> dict:
        """Drop one resident model on a worker — the console's Unload button. Files are never touched.

        Only a worker that exposes the per-model route (`POST /models/{id}/unload`, our CUDA worker) is asked:
        the native Mac worker has no per-model unload today, so it answers 409 rather than the app pretending
        something was released. The worker's own answers pass through (404 an unknown id, 409 busy).
        """
        r = self.workers.row(worker_id)
        if r is None:
            raise IngestError(404, "worker not found")
        if r["kind"] != "native" and not models_capable(r):
            await self.pool.probe(r)                  # capability comes from the worker's /health `models`
            r = self.workers.row(worker_id) or r
            if not models_capable(r):
                raise IngestError(409, "model unload is only available for workers that manage models "
                                       "(our GPU worker)")
        client = self.pool.client(r)
        unload = getattr(client, "unload_model", None)
        if unload is None:
            raise IngestError(409, "this worker does not support unloading one model at a time")
        try:
            res = await unload(model_id)
        except WorkerBusy as e:
            raise IngestError(409, str(e)) from e
        except WorkerStatusError as e:
            raise IngestError(404 if e.status == 404 else 502, str(e)) from e
        except WorkerError as e:
            raise IngestError(502, str(e)) from e
        self.pool.forget_probe(worker_id)
        if r["is_default"]:
            await self.health.refresh()
            self.health.publish()
        return res

    # --- MI (#64n–p): Unload when idle, per worker and per kind ---
    async def _idle_read(self, worker_id: str) -> tuple[dict, object, dict, dict | None]:
        """(row, client, health, idle block) of one worker, or the contract's refusal: 404 unknown worker,
        503 `worker_offline`, 502 `worker_error` (it answered, but not with a health), 409 `idle_unsupported`
        (neither the `idle` block nor a legacy `idle_unload_min`: a plain OpenAI-compatible server)."""
        r = self.workers.row(worker_id)
        if r is None:
            raise IdleError(404, "worker not found", "worker not found")
        client = self.pool.client(r)
        try:
            h = await client.health()
        except WorkerOffline as e:
            raise IdleError(503, "worker_offline", str(e)) from e
        except WorkerError as e:                      # it answered, but not with a health (token, model missing)
            raise IdleError(502, "worker_error", str(e)) from e
        block = idle_block(h)
        legacy = h.get("idle_unload_min")
        if block is None and (isinstance(legacy, bool) or not isinstance(legacy, (int, float))):
            raise IdleError(409, "idle_unsupported", f"{r['name']} has no idle-unload setting")
        return r, client, h, block

    def _idle_view(self, r: dict, h: dict, block: dict | None) -> dict:
        """The GET shape. Worker mode forwards the worker's kinds; legacy mode builds `whisper` from the top-level
        number (the app's `model_idle_unload_min` stays the source of truth there) and marks text/tts
        `worker_update_needed`."""
        if block is not None:
            kinds = {k: dict(v) for k, v in block["kinds"].items() if isinstance(v, dict)}
            if "minutes" in kinds.get("whisper", {}):           # a legacy write can leave 5.0 on the worker too
                kinds["whisper"]["minutes"] = _whole_minutes(kinds["whisper"]["minutes"])
            for k in IDLE_KINDS:
                kinds.setdefault(k, dict(IDLE_UPDATE_NEEDED))
            mode, saved = "worker", bool(block.get("saved"))
        else:
            loaded = [m for m in h.get("loaded_models") or [] if isinstance(m, str) and m]
            if not loaded and h.get("model_loaded") and h.get("loaded_model"):
                loaded = [h["loaded_model"]]
            # `minutes` as the contract's IdleValue where it can be: 5, not 5.0. A legacy `0` stays 0 ("unload
            # after every request", documented; not one of `options`), a fraction stays a fraction.
            whisper = {"supported": True, "reason": None, "minutes": _whole_minutes(h["idle_unload_min"]),
                       "default": None,
                       "floor": int(self.live.idle_floor(r["id"])), "loaded": bool(loaded or h.get("model_loaded")),
                       "busy": bool(h.get("busy")), "models": loaded, "vram_mb": None,
                       "last_used_at": h.get("last_used_at"), "idle_for_s": None, "unloads_in_s": None}
            kinds = {"whisper": whisper, "text": dict(IDLE_UPDATE_NEEDED), "tts": dict(IDLE_UPDATE_NEEDED)}
            # The app's `model_idle_unload_min` is the value for a legacy worker, and it is always stored (seeded
            # at first boot, so it survives restarts and is re-pushed): `saved` is always true here.
            mode, saved = "legacy", True
        return {"worker_id": r["id"], "worker_name": r["name"], "mode": mode, "saved": saved,
                "options": list(IDLE_OPTIONS), "kinds": kinds,
                "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}

    async def worker_idle(self, worker_id: str) -> dict:
        """`GET /api/workers/{id}/idle` (docs/API-CONTRACT.md → "Idle unload per kind")."""
        r, _client, h, block = await self._idle_read(worker_id)
        return self._idle_view(r, h, block)

    async def set_worker_idle(self, worker_id: str, changes: dict) -> dict:
        """`PUT /api/workers/{id}/idle`: `changes` = the validated kinds (`whisper`/`text`/`tts` → 1–1440 or
        "never"). Worker mode posts the per-kind keys; legacy mode (whisper only, no "never") writes
        `model_idle_unload_min` and pushes the legacy `{idle_unload_min}`. Answers the GET shape, re-read."""
        r, client, h, block = await self._idle_read(worker_id)
        if block is None and "idle" in h:
            # `idle: null`: a worker that owns its timers but could not build the block this time. Never the
            # legacy key there (it would be persisted as the owner's whisper setting): ask to try again.
            raise IdleError(502, "worker_error", f"{r['name']} could not report its idle timers; try again")
        if block is not None:
            for kind in IDLE_KINDS:
                if kind in changes and not (block["kinds"].get(kind) or {}).get("supported"):
                    raise IdleError(409, "kind_unsupported", f"{r['name']} has no {kind} idle timer", kind=kind)
            try:
                await client.set_idle(**changes)
            except WorkerOffline as e:
                raise IdleError(503, "worker_offline", str(e)) from e
            except WorkerStatusError as e:            # 400 invalid_idle, 500 idle_not_saved: the worker's own body
                raise IdleError(502, "worker_refused", str(e), worker=e.body) from e
            except WorkerError as e:
                raise IdleError(502, "worker_refused", str(e)) from e
        else:
            for kind in ("text", "tts"):
                if kind in changes:
                    raise IdleError(409, "kind_unsupported", f"update {r['name']} to set the {kind} idle timer",
                                    kind=kind)
            if changes.get("whisper") == "never":
                raise IdleError(409, "never_unsupported", f"update {r['name']} to switch the idle timer off")
            await self._set_legacy_idle(r, client, changes["whisper"])
        self.pool.forget_probe(worker_id)
        if r["is_default"]:
            await self.health.refresh()
            self.health.publish()
        return await self.worker_idle(worker_id)

    async def _set_legacy_idle(self, r: dict, client, minutes: int) -> None:
        """Legacy worker: the app's setting is the source of truth. Save it, push it to this worker (held at the
        Live floor), and let the default worker follow too when this one is not it."""
        self.db.set_setting("model_idle_unload_min", minutes)
        try:
            await client.set_config(max(minutes, self.live.idle_floor(r["id"])))
        except WorkerOffline as e:
            raise IdleError(503, "worker_offline", str(e)) from e
        except WorkerError as e:
            raise IdleError(502, "worker_refused", str(e)) from e
        if not r["is_default"]:
            await self.health.sync_idle_setting()

    async def delete_model(self, worker_id: str, model_id: str) -> dict:
        """Remove one model from the worker's disk (#48) — the console's Remove button.

        Only a worker that exposes the route (`DELETE /models/{id}`, our CUDA worker) is asked: the native Mac
        worker's models are managed by LM Studio, so it answers 409 rather than the app pretending a folder was
        removed. The worker's own status passes through, because each one is a real answer the console renders:
        409 `busy` / `model_loaded` / `downloading`, 404 `model_not_found`, 500 a volume that refuses the unlink.
        """
        r = self.workers.row(worker_id)
        if r is None:
            raise IngestError(404, "worker not found")
        if r["kind"] != "native" and not models_capable(r):
            await self.pool.probe(r)                  # capability comes from the worker's /health `models`
            r = self.workers.row(worker_id) or r
            if not models_capable(r):
                raise IngestError(409, "model removal is only available for workers that manage models "
                                       "(our GPU worker)")
        client = self.pool.client(r)
        delete = getattr(client, "delete_model", None)
        if delete is None:
            raise IngestError(409, "this worker has no route for removing a model from disk")
        try:
            res = await delete(model_id)
        except WorkerBusy as e:                       # 409: transcribing, in VRAM, or downloading
            raise IngestError(409, str(e)) from e
        except WorkerStatusError as e:                # 404 model_not_found, 500 a volume that refused
            raise IngestError(e.status if e.status in (404, 409, 500) else 502, str(e)) from e
        except WorkerError as e:
            raise IngestError(502, str(e)) from e
        self.pool.forget_probe(worker_id)             # the model list changed: re-probe on the next listing
        if r["is_default"]:
            await self.health.refresh()
            self.health.publish()
        return res


def _write_wav16k(path: str, pcm) -> None:
    """16 kHz mono float32 -> a 16-bit PCM WAV (stdlib), as kept for a Home Assistant utterance."""
    a = np.clip(np.asarray(pcm, dtype=np.float32), -1.0, 1.0)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((a * 32767).astype("<i2").tobytes())
