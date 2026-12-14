"""Job queue with one slot per worker: each worker runs one job at a time, workers run in parallel.

Dispatch: each queued job goes to its requested worker (else the default) when that worker is ready; if it is
busy the job waits for it; if it is offline / model missing / auth failed and routing is `next_ready`, the next
ready worker is used (workers.WorkerPool.pick). The worker actually used is recorded on the job.

State machine: queued -> running -> done | failed | cancelled
  * audio is decoded once to a PCM file on /data and sent in ~15-minute chunks (chunking.plan_chunks);
    each finished chunk is persisted (segments + chunks_done), so progress is exact per chunk
  * worker offline/busy/model missing while running -> back to queued (PCM kept), retried every WORKER_RETRY_SEC
  * cancel while queued -> cancelled at once; while running -> cancelled before the next chunk (the chunk in
    flight is discarded, earlier chunks are kept)
  * app restart: running -> queued (JobStore.recover_running), resumed from the last completed chunk
"""
import asyncio
import json
import logging
import os
import shutil
import time
from dataclasses import dataclass, replace

import numpy as np

from .audio import SAMPLE_RATE, DecodeError, decode_to_pcm
from .channels import mic_threshold, rms_per_second, span_silent, speech_energy, split_stereo, voiced_islands
from .cloud_stt import (PROVIDERS, _redact, CloudAuthError, CloudNoKey, CloudQuotaError, CloudUnavailable, forget_pieces,
                        status_for)
from .chunking import SPEECH_RMS_MIN, plan_chunks, speech_window, speech_windows
from .echo import echo_idx
from .fillers import apply_filters
from .ar_timing import split_blocks
from .models import (COHERE, LANGUAGES, cohere_languages_message, TRANSLATE_MODEL, COHERE_MIN_SEC, COHERE_VOCAB_SKIPPED,
                     DEFAULT_FALLBACK, DEFAULT_MODEL, DISPLAY, JOB_NAMES, PARAKEET, PARAKEET_MIN_EN_PROB, PROMPTABLE,
                     job_default, TURBO_AR,
                     TURBO_AR_TIMING_NOTE, TURBO_AR_VOCAB_SKIPPED, arabic_only_message, supports,
                     VOCAB_SKIPPED_NO_PROMPT, check_fallback, fallback_note, unchecked_note, for_task, translate_missing, used_name,
                     worker_id_for)
from .workers import cloud_provider, is_cloud, machine_label
from .events import Broker
from .health import HealthMonitor
from .ids import now_iso
from .jobs import TERMINAL, TASK_TRANSCRIBE, JobStore, remove_file
from .rules import clean_segments, prepare_prompt
from . import boost
from .worker_client import (TranscriptionWorker, WorkerAuthError, WorkerBusy, WorkerError, WorkerModelMissing,
                            WorkerModelNotInstalled, WorkerOffline, WorkerRejected, WorkerStalled, WorkerTimeout,
                            WorkerVramInsufficient)

log = logging.getLogger(__name__)
PROGRESS_CAP = 0.95
HEALTH_EVERY_SEC = 10          # watchdog: /health poll interval while a native worker is transcribing
HEALTH_MAX_FAILS = 3
DETECT_MIN_PROB = 0.5          # a bare (language, probability) answer below this counts for nothing
# BUG-10: Auto only ever picks Arabic or English (owner, 31 Oct). The vote adds each window's probability for the
# two over every window and both lanes: the winner needs real evidence (`DETECT_MIN_MASS`, the average probability
# the two share of a window) and a clear lead (`DETECT_MIN_SHARE` of the ar+en total); otherwise the job falls
# back to the Settings default language.
AUTO_LANGS = ("ar", "en")
# Scope of that rule (coordinator, 1 Nov): only console jobs (upload / record / link, and the A/B re-runs of those)
# and Live. The /v1 API, MCP and Home Assistant jobs keep detecting any language, so translating French still works.
AUTO_RESTRICTED_SOURCES = frozenset({"upload", "record", "link", "compare", "meeting"})
DETECT_MIN_MASS = 0.05
DETECT_MIN_SHARE = 0.7
DETECT_WINDOW_SAMPLES = 30 * SAMPLE_RATE   # a per-chunk detection listens to the chunk's first 30 s
DETECT_UNVERIFIED_WEIGHT = 0.6   # a worker that sends no probability at all: its ar/en guess counts a little
# BUG-11: a 507 is retried once after freeing what GPU sharing allows, then the job waits and goes back to the queue
# with a back-off for up to this long before it fails (owner Q4).
VRAM_REQUEUE_MAX_SEC = 300.0
VRAM_BACKOFF_CAP_SEC = 60.0
# P11 (Parakeet routing): a chunk is checked on up to this many windows of this length (samples) before it may go to
# Parakeet; a chunk this short gets one window.
PARAKEET_CHECK_WINDOWS = 3
PARAKEET_CHECK_SAMPLES = 30 * SAMPLE_RATE
PARAKEET_CHECK_MULTI_SAMPLES = 90 * SAMPLE_RATE


@dataclass(frozen=True)
class Route:
    """A job that asked for Parakeet: the worker ids of the two engines. `parakeet` is None when this worker cannot
    run it (a native or plain worker): every chunk then runs on the fallback with `fallback_reason: unavailable`."""
    parakeet: str | None
    fallback_key: str
    fallback: str | None
    unchecked: bool = False   # the fallback Whisper isn't downloaded: Auto cannot be checked, Parakeet runs unchecked
    detect_key: str = ""      # the Whisper that checks languages: the fallback, or Turbo when the fallback is Cohere
    detect: str | None = None  # its worker id (Cohere outputs no language, so it never detects)
    note: str | None = None   # the job's model_note when the Cohere fallback was swapped for Large-v3 (worker lacks it)


@dataclass
class ChunkRoute:
    key: str                  # the model key the chunk runs on (parakeet-v2 | the fallback key)
    model: str | None         # its worker id
    language: str | None      # the language sent with the chunk
    reason: str | None = None  # fallback_reason when a Parakeet job's chunk runs on the fallback


def _plain_prompt(language: str, user_prompt: str, job) -> tuple[str, list[str]]:
    """No vocabulary (a runner built without one): only the Arabic lead-in rule."""
    task = (job["task"] if job is not None and "task" in job.keys() else None) or TASK_TRANSCRIBE
    return prepare_prompt(language, user_prompt, task), []


class JobRunner:
    def __init__(self, store: JobStore, pool, broker: Broker, health: HealthMonitor,
                 tmp_dir: str, retry_sec: float, retention_days, filler_on=lambda: True, call_rule_on=lambda: True, echo_on=lambda: True,
                 prompt_fn=None, on_complete=None, quiet_opts=None, default_language=None, parakeet_fallback=None):
        self.on_complete = on_complete        # job_id -> None, after a job is done (A/B compare runs -> variants)
        self.filler_on = filler_on            # callable -> bool (setting filler_filter)
        self.call_rule_on = call_rule_on      # callable -> bool (setting filler_call_rule, two-channel jobs)
        self.echo_on = echo_on                # callable -> bool (setting echo_filter, two-channel jobs)
        self.prompt_fn = prompt_fn or _plain_prompt   # (language, user_prompt, job) -> (prompt, terms sent)
        self.quiet_opts = quiet_opts or (lambda: boost.options({}))   # callable -> boost.options() dict
        self.default_language = default_language or (lambda: "auto")  # callable -> the Settings "ar" | "en" | "auto"
        # callable -> the Settings parakeet_fallback_model ("large-v3" | "turbo"): what runs when audio is not English
        self.parakeet_fallback = parakeet_fallback or (lambda: DEFAULT_FALLBACK)
        # BUG-11: job id -> when its first 507 happened / how many times it was requeued for one (in memory)
        self._vram_since: dict[str, float] = {}
        self._vram_tries: dict[str, int] = {}
        self._not_before: dict[str, float] = {}   # job id -> time.monotonic() before which _tick leaves it queued
        self.store = store
        self.pool = pool                  # workers.WorkerPool
        # BUG-7: the GPU-sharing base (Services sets it after both exist). None = no speech-side decision.
        self.gpu_share = None
        self.broker = broker
        self.health = health
        self.tmp_dir = tmp_dir
        self.retry_sec = retry_sec
        self.retention_days = retention_days  # callable -> int | None (None = keep forever)
        self._claimed: set[str] = set()    # claimed by the dispatcher, run_job has not started yet
        self.active: dict[str, str] = {}   # worker_id -> job_id currently running there
        self._tasks: set[asyncio.Task] = set()
        self._cancel: set[str] = set()
        self._held: set[str] = set()      # audio kept past completion (a dictation translation may need it again)
        self._wake = asyncio.Event()
        self._waiters: dict[str, list[asyncio.Future]] = {}
        # P10 MW3: () -> True while no new job may start (a network change is about to recreate the app); jobs that
        # already run are left alone. Set by HostHelper.
        self.hold_fn = None
        # P4: row -> True while a speakers step is due for the job, so audio retention 0 keeps the audio until it ran
        # (the step deletes it afterwards). Set by Services.
        self.keep_audio_for = None
        # row -> True when a speakers step will run for the job: only then are word times worth asking for. Set by Services.
        self.speakers_wanted = None

    # --- public API ---
    def notify(self) -> None:
        self._wake.set()

    def publish(self, job_id: str) -> dict | None:
        job = self.store.public(job_id)
        if job:
            self.broker.publish("job", job)
        return job

    def cancel(self, job_id: str) -> dict | None:
        r = self.store.row(job_id)
        if not r:
            return None
        if r["status"] == "queued" and job_id in self._claimed:
            self._cancel.add(job_id)                 # claimed by the dispatcher, not started yet: run_job stops it
            self.store.update(job_id, cloud_wait_until=None)
        elif r["status"] == "queued":
            self._forget_vram(job_id)
            for _, pth in self.lanes(job_id, r["channels"] or 1):
                forget_pieces(pth)                   # P6: a rate-limited cloud job kept finished answers
            self.store.update(job_id, status="cancelled", finished_at=now_iso(), progress=0, eta_sec=None,
                              cloud_wait_until=None)
            self._resolve(job_id)
        elif r["status"] == "running":
            self._cancel.add(job_id)
        return self.publish(job_id)

    def hold_audio(self, job_id: str) -> None:
        """Keep this job's audio when it completes, even with audio retention 0 (until `release_audio`)."""
        self._held.add(job_id)

    def held_ids(self) -> frozenset[str]:
        """Jobs whose audio a dictation translation still needs: the retention sweep and auto clean-up skip them."""
        return frozenset(self._held)

    def release_audio(self, job_id: str) -> None:
        """End a hold: with audio retention 0 a finished job's audio goes now, as it would have at completion."""
        self._held.discard(job_id)
        r = self.store.row(job_id)
        if r is not None and r["status"] == "done" and not r["parent_id"] and self.retention_days() == 0:
            remove_file(r["audio_path"])
            self.store.update(job_id, audio_available=0)

    def forget(self, job_id: str) -> None:
        """Called on DELETE: if it is running, the result is discarded when the worker returns."""
        r = self.store.row(job_id)
        for _, pth in self.lanes(job_id, (r["channels"] if r else 1) or 1):
            forget_pieces(pth)
        if job_id in self.active.values():
            self._cancel.add(job_id)
        self._forget_vram(job_id)
        self._resolve(job_id)

    async def wait_terminal(self, job_id: str, timeout: float | None) -> dict | None:
        r = self.store.row(job_id)
        if r is None or r["status"] in TERMINAL:
            return self.store.public(job_id) if r else None
        fut = asyncio.get_running_loop().create_future()
        self._waiters.setdefault(job_id, []).append(fut)
        try:
            await asyncio.wait_for(asyncio.shield(fut), timeout)
        except asyncio.TimeoutError:
            pass
        finally:
            lst = self._waiters.get(job_id, [])
            if fut in lst:
                lst.remove(fut)
            if not lst:
                self._waiters.pop(job_id, None)
        return self.store.public(job_id)

    # --- loop ---
    async def run_forever(self) -> None:
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("queue loop error")
                await asyncio.sleep(self.retry_sec)

    @property
    def current(self) -> str | None:
        """A running job id (any worker); kept for callers that think in one-job-at-a-time terms."""
        return next(iter(self.active.values()), None)

    async def _tick(self) -> None:
        self._wake.clear()
        running = set(self.active.values())
        busy = set(self.active)
        held = self._held_back()
        now = time.monotonic()
        for row in ([] if held else self.store.queued()):
            if row["id"] in running or self._not_before.get(row["id"], 0.0) > now:
                continue                    # running, or backing off after a 507 (it holds no worker slot meanwhile)
            picked = await self.pool.pick(row["worker_req"], busy)
            if picked is None:
                await self._fail_unusable_cloud(row)
                continue
            if self._held_back():          # a network apply may have been queued during pick's await: start nothing
                break
            wrow, client = picked
            busy.add(wrow["id"])
            running.add(row["id"])
            self.active[wrow["id"]] = row["id"]
            self._claimed.add(row["id"])
            task = asyncio.create_task(self._slot(row, wrow, client), name=f"job-{row['id']}")
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        try:
            await asyncio.wait_for(self._wake.wait(), self.retry_sec)
        except asyncio.TimeoutError:
            pass

    async def _fail_unusable_cloud(self, row) -> None:
        """P6: a queued job whose cloud worker has no key or has its key rejected would wait for ever (the pool never
        moves a cloud job elsewhere on its own): fail it with the reason, so the card offers Run on This Mac. A rate
        limit or an outage is a wait, not a failure."""
        target = self.pool.target(row["worker_req"])
        if not is_cloud(target):
            return
        status = (await self.pool.probe(target))["status"]
        if status == "rate_limited":             # others wait behind the same limit: say until when
            until = status_for(target["id"]).rate_limited_until
            if until and row["cloud_wait_until"] != until:
                self.store.update(row["id"], cloud_wait_until=until)
                self.publish(row["id"])
            return
        if status not in ("auth_failed", "no_key"):
            return
        label = cloud_provider(target) and PROVIDERS[cloud_provider(target)]["label"] or target["name"]
        self._fail(row["id"], f"{label} has no API key: add one in System → Workers" if status == "no_key"
                   else f"{label} rejected the API key: update it in System → Workers",
                   "cloud_no_key" if status == "no_key" else "cloud_auth")
        self.drop_pcm(row["id"], row["channels"] or 1)

    def drop_pcm(self, job_id: str, channels: int) -> None:
        """Remove a queued job's kept PCM and the cloud answers kept for its resume."""
        for _, pth in self.lanes(job_id, channels):
            remove_file(pth)
            forget_pieces(pth)

    def _held_back(self) -> bool:
        if self.hold_fn is None:
            return False
        try:
            return bool(self.hold_fn())
        except Exception:                                  # noqa: BLE001 - a broken hold never stops the queue
            log.exception("queue hold check failed")
            return False

    async def _slot(self, row, wrow, client) -> None:
        try:
            await self.run_job(row, wrow, client)
        finally:
            self.active.pop(wrow["id"], None)
            self._claimed.discard(row["id"])
            self.notify()

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        for t in list(self._tasks):
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass

    def _resolve(self, job_id: str) -> None:
        for fut in self._waiters.pop(job_id, []):
            if not fut.done():
                fut.set_result(None)

    def _start_cloud(self, job_id: str, wrow, *, fresh: bool) -> None:
        """P6: record where the job runs. The usage counters are real billing, so they start at zero once and are
        never reset by a resume (or a re-decode); the per-language seconds restart with the chunks."""
        r = self.store.row(job_id)
        fields = {"cloud_provider": cloud_provider(wrow), "cloud_model": wrow["model"]}
        if r["cloud_requests"] is None:
            fields.update(cloud_sent_sec=0.0, cloud_requests=0, cost_usd_est=0.0, timestamps_approx=0)
        if fresh:
            fields["cloud_langs"] = None
        self.store.update(job_id, **fields)

    def _cloud_usage_fields(self, job_id: str, parts: list[dict]) -> dict:
        """P6 (plan 3.8): the job's usage columns after adding `parts` (cloud blocks): seconds, requests, estimate
        (null for a model without a known price) and the approximate-timestamps flag. Counts only; never any text."""
        r = self.store.row(job_id)
        sent, reqs, cost, approx = r["cloud_sent_sec"] or 0.0, r["cloud_requests"] or 0, r["cost_usd_est"], \
            bool(r["timestamps_approx"])
        for c in parts:
            sent += c.get("sent_sec") or 0.0
            reqs += c.get("requests") or 0
            cost = None if (c.get("usd_est") is None or cost is None) else cost + c["usd_est"]
            approx = approx or c.get("timestamps") == "approx"
        last = parts[-1]
        return {"cloud_provider": last.get("provider"), "cloud_model": last.get("model"),
                "cloud_sent_sec": round(sent, 3), "cloud_requests": reqs,
                "cost_usd_est": None if cost is None else round(cost, 6), "timestamps_approx": int(approx)}

    def _note_cloud(self, job_id: str, parts: list[dict]) -> None:
        """Write usage that is not part of a finished chunk (an interruption, a cancel, a failure)."""
        self.store.update(job_id, **self._cloud_usage_fields(job_id, parts))
        self._log_cloud(job_id)

    def _log_cloud(self, job_id: str) -> None:
        r = self.store.row(job_id)
        if r is not None:
            log.info("job %s cloud: %s %s, %.0f s sent in %s request(s)%s", job_id, r["cloud_provider"],
                     r["cloud_model"], r["cloud_sent_sec"] or 0, r["cloud_requests"],
                     "" if r["cost_usd_est"] is None else f", ~${r['cost_usd_est']:.4f}")

    @staticmethod
    def _cloud_code(e: Exception) -> str | None:
        """The job's `error_code` for a failure on a cloud worker (null for a decode error)."""
        if isinstance(e, CloudNoKey):
            return "cloud_no_key"
        if isinstance(e, CloudAuthError):
            return "cloud_auth"
        if isinstance(e, CloudQuotaError):
            return "cloud_quota"
        if isinstance(e, CloudUnavailable):
            return "cloud_unavailable"
        return "cloud_refused" if isinstance(e, WorkerError) else None

    def _note_partial(self, job_id: str, e: Exception) -> None:
        """P6: a chunk that was cut short (rate limit, outage, a later piece failing) still sent some pieces: count
        them now (the resume reuses their results and does not send or bill them again)."""
        c = getattr(e, "cloud", None)
        if isinstance(c, dict):
            self._note_cloud(job_id, [c])

    @staticmethod
    def _cloud_lang_fields(chunk_langs: list[tuple[str, float]], restricted: bool) -> dict:
        """The running seconds per reported language (persisted with the chunk) and the interim majority as the job's
        language."""
        totals: dict[str, float] = {}
        for lg, sec in chunk_langs:
            totals[lg] = totals.get(lg, 0.0) + sec
        fields = {"cloud_langs": json.dumps({k: round(v, 3) for k, v in totals.items()})}
        votes = {k: v for k, v in totals.items() if not restricted or k in AUTO_LANGS}
        if votes:
            fields["language_detected"] = max(votes, key=lambda lg: (votes[lg], lg == "ar"))
        return fields

    def _settle_cloud_language(self, job_id: str, chunk_langs: list[tuple[str, float]], restricted: bool) -> None:
        """P6 Auto: the duration-weighted majority of what the provider reported over ALL chunks. A console source
        only takes Arabic or English (BUG-10); with nothing usable (no language in the answers, e.g. the gpt-4o
        family, or another language) the Settings default language, else English, and `unsure` says it was a
        fallback. The job's language is never left empty."""
        usable = [(lg, s) for lg, s in chunk_langs if not restricted or lg in AUTO_LANGS]
        if usable:
            self._settle_language(job_id, usable)
            self.store.update(job_id, language_confidence=None)
            return
        fallback = self._default_language() or "en"
        log.info("job %s: the provider reported no usable language; using %s", job_id, fallback)
        self.store.update(job_id, language_detected=fallback, language_confidence="unsure")
        self.publish(job_id)

    def _requeue(self, job_id: str, reason: str) -> None:
        log.warning("job %s back to queue: %s", job_id, reason)
        r = self.store.row(job_id)
        done = (r["chunks_done"] or 0) / r["chunks_total"] if r and r["chunks_total"] else 0
        self.store.update(job_id, status="queued", progress=round(done, 4), eta_sec=None)
        self.publish(job_id)

    def _forget_vram(self, job_id: str) -> None:
        self._vram_since.pop(job_id, None)
        self._vram_tries.pop(job_id, None)
        self._not_before.pop(job_id, None)

    def _fail(self, job_id: str, error: str, code: str | None = None) -> None:
        log.warning("job %s failed: %s", job_id, error)
        self._forget_vram(job_id)
        self.store.update(job_id, status="failed", error=error[:1000], finished_at=now_iso(), eta_sec=None,
                          error_code=code, cloud_wait_until=None)
        self.publish(job_id)
        self._resolve(job_id)

    def pcm_path(self, job_id: str) -> str:
        return os.path.join(self.tmp_dir, f"{job_id}.f32")

    def lanes(self, job_id: str, channels: int) -> list[tuple[str | None, str]]:
        """(speaker, pcm path) per channel: mono = one lane; a call recording = L "you" + R "others"."""
        if channels == 2:
            return [("you", os.path.join(self.tmp_dir, f"{job_id}.L.f32")),
                    ("others", os.path.join(self.tmp_dir, f"{job_id}.R.f32"))]
        return [(None, self.pcm_path(job_id))]

    @staticmethod
    def _stored_bounds(row, lanes) -> list[list[int]] | None:
        raw = json.loads(row["chunk_bounds"]) if row["chunk_bounds"] else None
        if raw is None:
            return None
        if isinstance(raw, dict):
            return [raw.get(sp or "mono") for sp, _ in lanes] if all(raw.get(sp or "mono") for sp, _ in lanes) else None
        return [raw] if len(lanes) == 1 else None

    async def _prepare_pcm(self, row, lanes) -> tuple[list[list[int]], int, bool]:
        """Return (chunk bounds per lane, work items already done, decoded). Resumes if the PCM files and plan
        are intact; `decoded` says the PCM was written fresh (so a stored quiet-boost record no longer
        describes it: the new files are unboosted)."""
        bounds = self._stored_bounds(row, lanes)
        if bounds and all(os.path.exists(p) and os.path.getsize(p) == b[-1] * 4 for (_, p), b in zip(lanes, bounds)):
            return bounds, row["chunks_done"] or 0, False
        if not row["audio_available"] or not row["audio_path"] or not os.path.exists(row["audio_path"]):
            raise DecodeError("audio is no longer available (deleted by retention)")
        need = int((row["audio_sec"] or 0) * SAMPLE_RATE * 4 * 1.1 * len(lanes))
        free = shutil.disk_usage(self.tmp_dir).free
        if need and free < need:
            raise DecodeError(f"not enough free space on /data to decode: {free / 2**30:.1f} GB free, "
                              f"{need / 2**30:.1f} GB needed")
        if len(lanes) == 2:
            await split_stereo(row["audio_path"], lanes[0][1], lanes[1][1])
        else:
            await decode_to_pcm(row["audio_path"], lanes[0][1])
        new = [await asyncio.to_thread(plan_chunks, pth) for _, pth in lanes]
        if bounds == new:            # deterministic re-decode: keep finished chunks
            return bounds, row["chunks_done"] or 0, True
        stored = new[0] if len(lanes) == 1 else {sp: b for (sp, _), b in zip(lanes, new)}
        self.store.reset_chunks(row["id"], stored, chunks_total=sum(len(b) - 1 for b in new))
        return new, 0, True

    @staticmethod
    def _quiet_record(recs: dict, stereo: bool) -> dict:
        """The stored record: the lane boosted most at the top (L/"you" on a tie), every lane under `lanes`.

        A two-channel job always carries `lanes`, even when only one channel was measured, so the runner
        can tell which gain belongs to which lane.
        """
        key = max(recs, key=lambda k: recs[k]["gain_db"])
        out = dict(recs[key])
        if stereo:
            out["lanes"] = {sp: dict(rec) for sp, rec in recs.items()}
        return out

    async def _quiet(self, row, lanes) -> tuple[dict | None, list[np.ndarray | None]]:
        """P3.8 S2: measure each lane once, plan one uniform gain, apply it in place, persist `jobs.quiet`.

        Returns (record, the pre-boost 1-s RMS of each lane): the gates and filter rules are calibrated on
        the original levels, so the caller reuses those arrays instead of reading the boosted file again.

        Resume/retry safe: a job that already carries a record is never measured or boosted again (the PCM
        is modified in place, so a second pass would compound the gain). The record is written *before* the
        samples with `applied: false` and flipped to true after each write, so a crash or a failed write
        reads back as "no gain" (boost.repair) instead of dividing the RMS by a gain the PCM lacks. A boost
        never fails a job.

        `quiet_boost = off` records `{reason: "off", gain_db: 0}` without measuring anything; such a record
        is not a measurement, so a later run with the boost on measures then (the PCM is untouched).
        """
        arrays: list[np.ndarray | None] = [None] * len(lanes)
        if row["quiet"]:
            stored, changed = boost.repair(json.loads(row["quiet"]))
            if stored.get("reason") != "off":
                if changed:
                    self.store.update(row["id"], quiet=json.dumps(stored, ensure_ascii=False))
                return stored, arrays
        opts = self.quiet_opts()
        if opts.get("mode") == "off":
            out = boost.off_record()
            self.store.update(row["id"], quiet=json.dumps(out, ensure_ascii=False))
            return out, arrays
        stereo = len(lanes) > 1
        recs, plans = {}, []
        for i, (speaker, pcm) in enumerate(lanes):
            key = speaker or "mono"
            if not os.path.exists(pcm) or os.path.getsize(pcm) < 4:
                continue
            try:
                m, arrays[i] = await asyncio.to_thread(boost.measure_lane, pcm)
            except (OSError, ValueError) as e:      # a boost is an improvement, never a reason to fail a job
                log.warning("job %s: could not measure %s for the quiet boost: %s", row["id"], key, e)
                continue
            p = boost.plan(m, opts)
            recs[key] = boost.record(m, p, opts["mode"], applied=not p["gain_db"])
            if p["gain_db"]:
                plans.append((key, pcm, p["gain_db"]))
        if not recs:
            return None, arrays
        self.store.update(row["id"], quiet=json.dumps(self._quiet_record(recs, stereo), ensure_ascii=False))
        for key, pcm, gain in plans:
            try:
                await asyncio.to_thread(boost.apply_in_place, pcm, gain)
            except (OSError, ValueError) as e:
                log.warning("job %s: could not apply the quiet boost to %s: %s", row["id"], key, e)
                recs[key] = boost.unapplied(recs[key])      # the PCM is untouched: say so, do not divide
            else:
                recs[key]["applied"] = True
                rec = recs[key]
                log.info("job %s: %s quiet speech boosted %+.1f dB (speech %.0f -> %.0f dBFS, background %s, "
                         "peak %.0f dBFS)", row["id"], key, gain, rec["rms_before"], rec["rms_after"],
                         "n/a" if rec["snr_db"] is None else f"{rec['snr_db']:.0f} dB", rec["peak"])
        out = self._quiet_record(recs, stereo)
        self.store.update(row["id"], quiet=json.dumps(out, ensure_ascii=False))
        return out, arrays

    @staticmethod
    def work_items(bounds: list[list[int]]) -> list[tuple[int, int]]:
        """(lane, chunk) in processing order: chunks interleaved across lanes (L0, R0, L1, R1, ...)."""
        out = []
        for i in range(max(len(b) - 1 for b in bounds)):
            for lane, b in enumerate(bounds):
                if i < len(b) - 1:
                    out.append((lane, i))
        return out

    async def run_job(self, row, wrow, client) -> None:
        job_id = row["id"]
        lanes = self.lanes(job_id, row["channels"] or 1)
        keep_pcm = False
        # The dispatcher claimed this job a moment ago: a cancel (or a retry on another worker) since then wins.
        fresh_row = self.store.row(job_id)
        self._claimed.discard(job_id)
        if fresh_row is None or fresh_row["status"] != "queued":
            self._cancel.discard(job_id)
            return
        if job_id in self._cancel:
            self.drop_pcm(job_id, row["channels"] or 1)
            return self._finish_cancel(job_id)
        probe = await self.pool.probe(wrow)
        wrow = self.pool.store.row(wrow["id"]) or wrow      # picks up the model-management capability from the probe
        cloud = is_cloud(wrow)                              # P6: audio goes to a provider; the guards below key on it
        name = row["model_req"] if row["model_req"] in (*JOB_NAMES, COHERE) else DEFAULT_MODEL
        if cloud and (name == TURBO_AR or (name == COHERE and row["model_explicit"])):
            # the worker became a cloud one after the job was queued: never a silent swap to another model
            return self._fail(job_id, f"{DISPLAY[name]} runs locally: pick a local worker, then retry",
                              "cloud_not_allowed")
        if cloud and name in (PARAKEET, COHERE):
            name = DEFAULT_MODEL                            # Parakeet never runs on the cloud (refused at ingest)
        # Owner 29 Oct: Turbo can't translate, so a translate job runs on Large-v3 (and says so). A worker that
        # serves its own configured model (plain OpenAI-compatible server) can't be switched: no note there.
        # Parakeet can't translate either, so it never reaches the routing below on a translation.
        name, note = for_task(name, row["task"] or TASK_TRANSCRIBE)
        if name == COHERE and not supports(wrow, COHERE) and not row["model_explicit"]:  # default on the Mac: Large-v3
            name, note = TRANSLATE_MODEL, (f"{DISPLAY[COHERE]} isn't available on {wrow['name']} — "
                                           f"transcribed with {DISPLAY[TRANSLATE_MODEL]}")
        if name in (TURBO_AR, COHERE) and not supports(wrow, name):
            # #68: never silently run another model: a worker that doesn't list the row can't serve this job
            return self._fail(job_id, f"{DISPLAY[name]} isn't available on {wrow['name']}; pick another model "
                                      "or worker, then retry", "model_unsupported")
        # weak on short clips; an unknown length (webm/opus records none until decoded) is not "short"
        # shortcut: a webm under 4 s stays on Cohere, move this check after decode (total_sec) if that matters
        if name == COHERE and row["audio_sec"] is not None and row["audio_sec"] < COHERE_MIN_SEC and not row["model_explicit"]:
            name, note = DEFAULT_MODEL, f"Too short for {DISPLAY[COHERE]} — transcribed with {DISPLAY[DEFAULT_MODEL]}"
        ar_model = name == TURBO_AR
        cohere = name == COHERE
        # P11: a job that asked for Parakeet, else None. `compare` counts as console on purpose: a Parakeet Compare
        # uses the Cohere fallback like the console does.
        route = None if cloud else self._route_for(wrow, name, row["source"] in AUTO_RESTRICTED_SOURCES)
        if route is not None and route.note:
            note = route.note
        if route is not None:
            # Detection (and every non-English chunk) runs on the fallback Whisper; Parakeet only ever gets a chunk
            # that was checked as English. A worker that cannot run it makes the whole job a fallback one.
            model = route.detect
            name = PARAKEET if route.parakeet else route.fallback_key
        else:
            model = worker_id_for(wrow, name)     # MLX repo id / CUDA model id; None = the worker's own model
        # the model key the worker is being asked for (error messages): detection runs on the fallback when Auto
        cur_key = route.detect_key if (route is not None and row["language_req"] == "auto") else name
        shown = {} if route is not None else {      # a Parakeet job names its model once a chunk has really run
            "model": used_name(wrow, name), "transcribed_by": machine_label(wrow, probe, DISPLAY[name] if model else None)}
        self.store.update(job_id, status="running", started_at=row["started_at"] or now_iso(), error=None,
                          error_code=None, cloud_wait_until=None,
                          worker_id=wrow["id"], worker_label=wrow["name"], model_note=note if model else None,
                          **shown)
        # Cohere outputs no detected language: detection runs on the default Whisper, never on Cohere
        detect_model = worker_id_for(wrow, DEFAULT_MODEL) if cohere else model
        if ar_model:
            self.store.update(job_id, model_note=TURBO_AR_TIMING_NOTE)    # its line timings are estimated
        self.publish(job_id)
        unnoted: list[dict] = []       # P6: `cloud` blocks of billed requests not yet written to the job (see finally)
        try:
            bounds, done, decoded = await self._prepare_pcm(row, lanes)
            if decoded:
                # Fresh (unboosted) PCM: the stored record no longer describes these files, so measure again.
                self.store.update(job_id, quiet=None)
            if cloud:
                self._start_cloud(job_id, wrow, fresh=not done)
            quiet, measured = await self._quiet(self.store.row(job_id), lanes)   # P3.8 S2: one gain per lane, once
            total_sec = max(b[-1] for b in bounds) / SAMPLE_RATE
            work = self.work_items(bounds)
            self.store.update(job_id, audio_sec=round(total_sec, 3), chunks_total=len(work))
            stereo = len(lanes) == 2
            fillers = bool(self.filler_on())
            call_rule = bool(self.call_rule_on())
            # Not for a two-lane call: words snap a line's span to its words, so a hallucinated credit on the silent
            # lane would shrink under LONG_SPAN_SEC / CALL_SPAN_SEC and escape the filler rules (the "you" lane never splits).
            # The dialect Turbo never gets word times (its lines are estimated inside its ~30 s blocks, on every worker).
            want_words = (row["task"] or TASK_TRANSCRIBE) == TASK_TRANSCRIBE and not stereo and not ar_model and (
                self.speakers_wanted is not None and bool(self.speakers_wanted(row)))
            rms = None
            if stereo or fillers:
                # The pre-boost 1-s RMS the quiet boost measured is reused when it is there (no second read
                # of the file); a resumed job measures the boosted file and divides the gain back out.
                rms = [m if m is not None else await asyncio.to_thread(rms_per_second, pth)
                       for m, (_, pth) in zip(measured, lanes)]
                if quiet:
                    # The PCM is boosted, but the gates and the filter rules are calibrated on the original
                    # levels (GATE_RMS, the mic islands, the filler near-silence floor): a uniform gain scales
                    # every 1-s RMS exactly, so divide it back out instead of re-decoding the audio.
                    gains = boost.lane_gains(quiet, [sp or "mono" for sp, _ in lanes])
                    for (speaker, _), arr, m in zip(lanes, rms, measured):
                        g = gains.get(speaker or "mono", 0.0)
                        if g and m is None:
                            arr /= 10 ** (g / 20.0)
            # BUG-7: this worker is about to load the speech model (detection, then the first chunk). If it does
            # not fit next to an LM Studio model — Home Assistant keeps its chat model resident and never
            # unloads it — free the LM Studio models the plan allows first (ours, then the owner's may-unload
            # ones): the clean-up path's decision, on the speech side. Nothing happens when it fits, is
            # resident, or nothing is allowlisted; `prepare_speech` already swallows its own failures, and this
            # guard keeps a broken decision (or a future change to it) from failing the job either way.
            first_model = model
            if route is not None and route.parakeet and row["language_req"] == "en":
                first_model = route.parakeet           # a chosen-English job loads Parakeet first (no detection)
            if first_model and self.gpu_share is not None and not cloud:     # a provider has no GPU to make room on
                try:
                    await self.gpu_share.prepare_speech(worker_id=wrow["id"], model_id=first_model,
                                                        task="transcription", audio_s=row["audio_sec"])
                except Exception:
                    log.warning("gpu share: the speech-side decision failed — transcribing anyway", exc_info=True)
            r = self.store.row(job_id)
            lang_req = r["language_req"]
            if ar_model and lang_req == "auto":              # #68: this model reads Arabic only (a row from a path
                lang_req = "ar"                              # that did not normalise it): the model fixes the language
                self.store.update(job_id, language_req="ar", language_source="model")
                r = self.store.row(job_id)
            elif ar_model and lang_req != "ar":
                return self._fail(job_id, arabic_only_message(), "language_unsupported")
            # P8: every chunk goes out with the job's task ('transcribe', or 'translate' -> English).
            job_task = r["task"] or TASK_TRANSCRIBE
            lean = "en"                                    # the unsure + Auto case's fallback: ar/en, never id/de
            restricted = r["source"] in AUTO_RESTRICTED_SOURCES   # Auto picks only ar/en (console jobs)
            chunk_langs: list[tuple[str, float]] = []      # unsure + Auto: (language, seconds) per chunk
            if cloud and done and lang_req == "auto" and r["cloud_langs"]:
                # a resumed Auto job (rate limit): the languages its finished chunks reported still count
                chunk_langs.extend((lg, float(sec)) for lg, sec in json.loads(r["cloud_langs"]).items())
            if route is not None and route.parakeet and lang_req == "auto":
                # Review W2: Auto needs the fallback Whisper to check the language. Without it on the worker, skip the
                # detection and run Parakeet, saying so (English-capable job, never a failure).
                if await self.pool.model_installed(wrow, route.detect) is False:
                    route = replace(route, unchecked=True)
                    self.store.update(job_id, model_note=unchecked_note(route.detect_key, wrow["name"]))
            if lang_req != "auto":
                language = lang_req
                self.store.update(job_id, language_detected=lang_req,
                                  language_source="model" if r["language_source"] == "model" else "chosen")
            elif cloud:
                # P6 (plan 3.5): no app-side detection (it would be extra paid calls with no probabilities): the
                # provider detects per request, and `_settle_language` takes the duration-weighted majority below.
                language = None
                self.store.update(job_id, language_source="detected")
            elif route is not None and route.unchecked:
                # Review W2: only the routing assumes English here; nothing is written as "detected" (it was not).
                # The job's language stays null and `model_note` says the language was not checked.
                language = "en"
            elif r["language_detected"] and (done or r["language_source"] == "detected"):
                language = r["language_detected"]            # resumed job: keep what was detected
            elif not restricted:
                # /v1, MCP, Home Assistant: any language (Decision 2a as it always was): one ~30 s window; unsure ->
                # every chunk detects for itself and the first chunk's answer is kept.
                language = await self._detect_any(job_id, client, self._detect_sources(lanes, rms)[0], detect_model, wrow,
                                                  row["audio_sec"])
                self._forget_vram(job_id)
            else:
                # Decision 2a + BUG-10: detect on ~30 s windows of speech spread over the recording (both channels
                # of a call), without the prompt, vote between Arabic and English, then fix the language for every
                # chunk (so the Arabic lead-in applies and chunks can't re-detect differently). Unsure -> the
                # Settings default language; that being Auto too -> every chunk detects for itself.
                language, lean = await self._detect(job_id, client, self._detect_sources(lanes, rms), detect_model, wrow,
                                                    row["audio_sec"])
                self._forget_vram(job_id)                # W1: a finished detection is progress too
            if cohere and language and language not in LANGUAGES[COHERE]:   # detected outside its 14: say so, no swap
                return self._fail(job_id, cohere_languages_message(language), "language_unsupported")
            # P3.8 S1: the owner's vocabulary + the Arabic lead-in (a /v1 job keeps its own prompt).
            # The terms sent are recorded on the job, so the UI can show what Whisper was told.
            prompt, vocab_used = self.prompt_fn(language or lang_req, r["prompt"], r)
            terms = list(vocab_used)                     # what a Whisper chunk sends (a Parakeet chunk sends none)
            has_prompt = bool(terms or (r["prompt"] or "").strip())
            if ar_model or cohere:                       # #68: no prompt, no word list (mirrors Parakeet)
                prompt, vocab_used = "", []
                self.store.update(job_id, vocab_skipped=(
                    COHERE_VOCAB_SKIPPED if cohere else TURBO_AR_VOCAB_SKIPPED) if has_prompt else None)
            if route is not None:
                self._sync_parts(job_id, wrow, probe, route, terms, has_prompt)    # a resumed job: re-derive the fields
                vocab_used = json.loads(self.store.row(job_id)["vocab_used"] or "[]")
            else:
                self.store.update(job_id, vocab_used=json.dumps(vocab_used, ensure_ascii=False))
            if vocab_used:
                log.info("job %s: prompt has %d vocabulary term(s), %d chars", job_id, len(vocab_used), len(prompt))
            language_fixed = language is not None
            total_work = sum(b[-1] for b in bounds) / SAMPLE_RATE
            done_sec = sum((bounds[ln][i + 1] - bounds[ln][i]) for ln, i in work[:done]) / SAMPLE_RATE
            if route is not None and restricted and language_fixed and lang_req == "auto" and done and done_sec:
                # Review W1: a resumed job counts the audio finished in an earlier run (as the job's language), so
                # a short last chunk in another language cannot flip a long job when the settle runs
                chunk_langs.append((language, done_sec))
            for n in range(done, len(work)):
                if job_id in self._cancel:
                    return self._finish_cancel(job_id)
                lane, i = work[n]
                chunk_lang = language
                chunk = None                                # P11: where this chunk ran (None = silent / not routed)
                lang_fields: dict = {}                      # P6: columns written with this chunk (cloud language seconds)
                speaker, pcm = lanes[lane]
                start, end = bounds[lane][i], bounds[lane][i + 1]
                chunk_sec = (end - start) / SAMPLE_RATE
                t0 = time.monotonic()
                if stereo and span_silent(rms[lane], start / SAMPLE_RATE, end / SAMPLE_RATE):
                    result, wall = {"segments": []}, 0.0      # RMS gate: nothing said on this side, skip Whisper
                    log.info("job %s: %s chunk %d is silent, skipped", job_id, speaker, i + 1)
                else:
                    # Mic channel of a call: send only its voiced islands (decision 21), else the whole chunk.
                    c0, c1 = start / SAMPLE_RATE, end / SAMPLE_RATE
                    # P6: a cloud worker gets the whole lane chunk (one request, not many tiny billed ones).
                    spans = (voiced_islands(rms[lane], c0, c1, mic_threshold(rms[lane]))
                             if stereo and speaker == "you" and not cloud and not cohere else [(c0, c1)])
                    result = {"segments": [], "language": None}
                    chunk_lang, chunk_model, chunk_prompt = language, model, prompt
                    if route is not None and spans:
                        # P11: Parakeet only for a chunk that was checked as English; the rest runs on the fallback
                        chunk = await self._route_chunk(
                            route, client, pcm, int(spans[0][0] * SAMPLE_RATE), int(c1 * SAMPLE_RATE), wrow,
                            row["audio_sec"], lang_req, language, lean, restricted)
                        chunk_lang, chunk_model, cur_key = chunk.language, chunk.model, chunk.key
                        if not PROMPTABLE[chunk.key]:
                            chunk_prompt = ""                   # a transducer / Cohere takes no word list
                        if chunk.key == COHERE:
                            spans = [(c0, c1)]                  # whole chunk, no call islands (as a Cohere job)
                    elif language is None and (restricted or cohere) and spans and not cloud:
                        # Cohere can't detect: an unsure /v1 job (short Hermes clip) picks ar/en per chunk, never none
                        # shortcut: ar/en only, so an unsure fr/tr clip is read as ar/en; use detect's top language if that matters
                        # W5: once per chunk window (from its first voiced span), reused by every island of it
                        chunk_lang = await self._chunk_language(
                            client, pcm, int(spans[0][0] * SAMPLE_RATE), int(c1 * SAMPLE_RATE), detect_model, wrow,
                            row["audio_sec"], lean)
                    for a, b in spans:
                        if job_id in self._cancel:
                            break                               # cancel also works between islands
                        sa, sb = int(a * SAMPLE_RATE), int(b * SAMPLE_RATE)
                        for attempt in (0, 1):
                            task = asyncio.create_task(self._guarded(wrow, chunk_model, row["audio_sec"], lambda: client.transcribe(
                                pcm, chunk_lang, chunk_prompt, (sb - sa) / SAMPLE_RATE, start_byte=sa * 4,
                                length=(sb - sa) * 4, model=chunk_model, task=job_task,
                                words=want_words)))
                            try:
                                await self._track_progress(job_id, task, time.monotonic(), done_sec + (a - c0), b - a,
                                                           total_work, client if wrow["kind"] == "native" else None)
                                part = task.result()
                                break
                            except WorkerModelNotInstalled:
                                if attempt or route is None or chunk is None or chunk.key != PARAKEET:
                                    raise
                                # Parakeet was listed but is gone (stale list): this chunk runs on the job's Whisper
                                # fallback, never a failed job
                                log.warning("job %s: Parakeet is not installed on %s; chunk %d runs on %s", job_id,
                                            wrow["name"], i + 1, route.fallback_key)
                                self.pool.store.forget_models_list(wrow["id"])
                                chunk = ChunkRoute(route.fallback_key, route.fallback, chunk_lang, "unavailable")
                                # shortcut: a stale Parakeet chunk sent to a Cohere fallback keeps its voiced islands and
                                # skips the <4 s check, upgrade if it shows
                                chunk_model, cur_key = chunk.model, chunk.key
                                chunk_prompt = prompt if PROMPTABLE[chunk.key] else ""
                        if part.get("cloud"):
                            unnoted.append(part["cloud"])
                        result["language"] = result["language"] or part.get("language")
                        # Clamp to the island: Whisper pads a short input to 30 s and can report an end inside the
                        # padding, which made short real phrases look >= 20 s long (call rule) (QA round 5).
                        span = b - a
                        result["segments"] += [
                            {**sg, "start": min(float(sg["start"]), span) + a - c0,
                             "end": min(float(sg["end"]), span) + a - c0,
                             **({"words": [[min(x, span) + a - c0, min(y, span) + a - c0] for x, y in sg["words"]]}
                                if sg.get("words") else {})}
                            for sg in part.get("segments") or []]
                    if restricted and result["segments"] and chunk_lang and (
                            language is None or (route is not None and lang_req == "auto")):
                        chunk_langs.append((chunk_lang, chunk_sec))
                    if cloud and lang_req == "auto" and result["segments"] and result.get("language"):
                        chunk_langs.append((result["language"], chunk_sec))     # what the provider detected
                        lang_fields = self._cloud_lang_fields(chunk_langs, restricted)
                    if len(spans) != 1 or spans[0] != (c0, c1):
                        log.info("job %s: %s chunk %d: sent %d voiced island(s), %.0f of %.0f s", job_id, speaker,
                                 i + 1, len(spans), sum(b - a for a, b in spans), c1 - c0)
                    wall = time.monotonic() - t0
                if job_id in self._cancel or self.store.row(job_id) is None:
                    return self._finish_cancel(job_id)
                # BUG-10: no `language = language or result["language"]` here — that locked the whole job onto the
                # first work item's guess (often a one-second island of the quiet lane). Unsure + Auto means every
                # chunk detects for itself.
                count = self.store.next_idx(job_id)
                raw_segs = result.get("segments") or []
                if ar_model:
                    raw_segs = split_blocks(raw_segs)        # #68: sentence-level lines inside the ~30 s blocks
                segs = clean_segments(raw_segs, offset=start / SAMPLE_RATE, start_idx=count,
                                      max_end=end / SAMPLE_RATE)
                if stereo:
                    segs = [dict(sg, speaker=speaker) for sg in segs]
                # Non-destructive: everything is stored; filtered segments are flagged (see fillers.apply_filters).
                segs = apply_filters(segs, chunk_end=end / SAMPLE_RATE, rms=rms[lane] if rms else None,
                                     stereo=stereo, filler_on=fillers, call_rule_on=call_rule)
                dropped = [d for d in segs if d["filtered"]]
                if dropped:
                    log.info("job %s: filtered %d segment(s): %s", job_id, len(dropped),
                             "; ".join(f"{d['start']:.1f}s [{d['filter_reason']}] {len(d['text'])} chars"   # never the text
                                       for d in dropped))
                # An unsure ar/en job never locks onto chunk 0 (a resume would keep it): the final language is the
                # duration-weighted majority of its chunks, written after the loop. Any-language jobs keep chunk 0's.
                first_lang = (result.get("language") if n == 0 and lang_req == "auto" and not language_fixed
                              and not restricted and not cloud else None)
                if not restricted and not cloud:
                    language = language or result.get("language")
                self._forget_vram(job_id)                # W1: progress ends the 507 wait; only a stuck job times out
                done_sec += chunk_sec
                progress = min(0.99, done_sec / total_work)
                # P6: the chunk's usage and language seconds are written in the chunk's own transaction, so a crash
                # can neither lose them nor count them twice on the resume
                extra = {**(self._cloud_usage_fields(job_id, unnoted) if unnoted else {}), **lang_fields} or None
                if stereo:
                    self.store.merge_chunk(job_id, segs, n + 1, wall, first_lang, progress, extra)
                else:
                    self.store.append_chunk(job_id, segs, n + 1, wall, first_lang, progress, extra)
                if unnoted:
                    self._log_cloud(job_id)
                unnoted.clear()
                log.info("job %s chunk %d/%d%s: %.0fs audio in %.1fs (%.1fx), %d segments", job_id, n + 1, len(work),
                         f" ({speaker})" if speaker else "", chunk_sec, wall, chunk_sec / wall if wall else 0, len(segs))
                if route is not None and chunk is not None:
                    self._note_chunk(job_id, wrow, probe, route, chunk, chunk_sec, terms, has_prompt)
                self.publish(job_id)
                self.broker.publish("segments", {"job_id": job_id, "segments": self.store.segments(job_id),
                                                 "chunks_done": n + 1, "chunks_total": len(work)})
            if stereo:
                await self._mark_echo(job_id, lanes, hide=bool(self.echo_on()))
            if route is not None:
                self._sync_parts(job_id, wrow, probe, route, terms, has_prompt, final=True)
            if cloud and lang_req == "auto":
                self._settle_cloud_language(job_id, chunk_langs, restricted)
            elif chunk_langs and (not language_fixed or any(lg != language for lg, _ in chunk_langs)):
                self._settle_language(job_id, chunk_langs)    # a fixed job language only moves on a real override
        except (WorkerOffline, WorkerBusy, WorkerAuthError, WorkerModelMissing) as e:
            if isinstance(e, (WorkerTimeout, WorkerStalled)) and wrow["kind"] == "native":
                await self._watchdog_restart(wrow, client, job_id, str(e))
            status = ("auth_failed" if isinstance(e, WorkerAuthError) else
                      "model_missing" if isinstance(e, WorkerModelMissing) else
                      "busy" if isinstance(e, WorkerBusy) else "offline")
            self.pool.mark(wrow["id"], status, str(e))
            self._note_partial(job_id, e)
            if getattr(e, "until", None):
                # P6: the provider said when to come back; the job keeps its finished chunks and waits for it
                self._not_before[job_id] = time.monotonic() + max(0.0, e.until - time.time())
                self.store.update(job_id, cloud_wait_until=e.until)
            if wrow["is_default"] and status != "busy":
                self.health.mark_offline(str(e), auth=status == "auth_failed")
                if status == "model_missing":
                    self.health.online, self.health.last["model_present"] = True, False
            keep_pcm = True
            self._requeue(job_id, str(e))
            if job_id in self._cancel:
                self.cancel(job_id)
                keep_pcm = False
            await asyncio.sleep(self.retry_sec)
            return
        except WorkerVramInsufficient as e:
            shown = used_name(wrow, cur_key)             # QA S2: the job's real model (large-v3), not the default key
            keep_pcm = await self._vram_wait(job_id, e, DISPLAY.get(shown, shown))
            if keep_pcm and job_id in self._cancel:
                self.cancel(job_id)
                keep_pcm = False
            if keep_pcm:
                # W2: no sleep inside the worker slot (cancel/delete work at once, other jobs are not blocked):
                # _tick leaves the job queued until this time.
                self._not_before[job_id] = time.monotonic() + self._vram_backoff(job_id)
            return
        except WorkerModelNotInstalled:
            if note and route is None:            # a translation that needed Large-v3: never fall back to Turbo
                return self._fail(job_id, translate_missing(wrow["name"]) + ", then retry")
            return self._fail(job_id, f"{DISPLAY.get(cur_key, cur_key)} isn't downloaded on {wrow['name']}; download it in "
                                      "System → Models, then retry")
        except (WorkerError, DecodeError) as e:
            self._note_partial(job_id, e)
            if unnoted:
                self._note_cloud(job_id, unnoted)
                unnoted.clear()
            code = None
            if isinstance(e, WorkerRejected):
                code = f"worker_{e.status}"
            elif cloud:
                code = self._cloud_code(e)
            return self._fail(job_id, str(e), code)
        except asyncio.CancelledError:
            keep_pcm = True
            self._requeue(job_id, "app shutting down")
            raise
        except Exception as e:
            log.exception("job %s crashed", job_id)
            self._note_partial(job_id, e)
            if unnoted:                     # write the billed usage before _fail publishes the final card
                self._note_cloud(job_id, unnoted)
                unnoted.clear()
            return self._fail(job_id, f"internal error: {type(e).__name__}: "
                                      f"{_redact(str(e), wrow.get('token'))}")
        finally:
            if unnoted:                     # a cancel, a crash or a failure right after billed requests: count them
                self._note_cloud(job_id, unnoted)
                unnoted.clear()
            if not keep_pcm:
                for _, pth in lanes:
                    remove_file(pth)
                    forget_pieces(pth)      # the results kept for a resume are not needed any more
        self._complete(job_id)

    async def _mark_echo(self, job_id: str, lanes, hide: bool) -> None:
        """P4 S5: find mic lines that repeat the system audio (needs both lanes whole, so after the last chunk) and
        hide them when `hide` (setting echo_filter); the count is kept either way, so the "echo isn't hidden" note
        only shows on calls that had echo. A failure here only leaves the echo visible: the transcript is complete."""
        try:
            hits = await asyncio.to_thread(echo_idx, self.store.segments(job_id, include_filtered=True),
                                           lanes[0][1], lanes[1][1])
            self.store.update(job_id, echo_found=len(hits))
            if hits and hide:
                self.store.set_filter_flags(job_id, [(i, True, "echo") for i in sorted(hits)])
            log.info("job %s: %d echo line(s) found, %s", job_id, len(hits), "hidden" if hide else "not hidden")
        except Exception:
            log.warning("job %s: echo detection failed, echo lines stay visible", job_id, exc_info=True)

    @staticmethod
    def _detect_sources(lanes, rms) -> list[str]:
        """The lanes language detection listens to: a call recording's two channels (a quiet "you" lane alone
        proved nothing, BUG-10) minus any that never rises above the gate; a mono file's single lane."""
        if len(lanes) < 2 or rms is None:
            return [lanes[0][1]]
        sources = [pth for (_, pth), arr in zip(lanes, rms) if speech_energy(arr) > 0]
        return sources or [lanes[max(range(len(lanes)), key=lambda k: speech_energy(rms[k]))][1]]

    async def _detect_any(self, job_id: str, client, pcm: str, model: str | None, wrow, audio_s) -> str | None:
        """Any-language detection (/v1, MCP, Home Assistant): the language code on one ~30 s window when it is
        confident, else None (every chunk detects for itself). The job's `language_source` is written either way."""
        start, n = await asyncio.to_thread(speech_window, pcm)
        try:
            det = await self._guarded(wrow, model, audio_s, lambda: client.detect(pcm, start * 4, n * 4, model=model))
        except (WorkerOffline, WorkerAuthError, WorkerBusy, WorkerModelMissing, WorkerVramInsufficient):
            raise                                            # requeue as for a chunk
        except WorkerError as e:
            log.warning("job %s: language detection failed (%s); auto-detecting per chunk", job_id, e)
            self.store.update(job_id, language_source="detected")
            return None
        lang, prob = det.get("language"), det.get("probability")
        if not lang or prob is None or prob < DETECT_MIN_PROB:
            log.warning("job %s: language detection unsure (%s, p=%s); auto-detecting per chunk", job_id, lang, prob)
            self.store.update(job_id, language_source="detected")
            return None
        log.info("job %s: detected %s (p=%.2f) on %.0f s from %.1f s", job_id, lang, prob, n / SAMPLE_RATE,
                 start / SAMPLE_RATE)
        self.store.update(job_id, language_detected=lang, language_source="detected")
        self.publish(job_id)
        return lang

    # --- P11: Parakeet routing (English audio -> Parakeet, everything else -> the fallback Whisper) ---
    def _fallback_key(self) -> str:
        try:
            return check_fallback(self.parakeet_fallback(), allow_cohere=True)
        except Exception:                                    # noqa: BLE001 - a broken setting read is the default
            log.warning("could not read the Parakeet fallback model", exc_info=True)
            return DEFAULT_FALLBACK

    def _route_for(self, wrow, name: str, console: bool) -> Route | None:
        """A job that asked for Parakeet: the worker ids of Parakeet and of the fallback model; None for any other
        model (those jobs run exactly as before). A Cohere fallback is for console jobs on a worker that has it;
        language checks then run on Turbo."""
        if name != PARAKEET:
            return None
        fb = self._fallback_key()
        if fb == COHERE and not console:
            fb = job_default(fb)
        note = None
        if fb == COHERE and not supports(wrow, COHERE):
            fb = TRANSLATE_MODEL
            note = (f"{DISPLAY[COHERE]} isn't available on {wrow['name']} — "
                    f"non-English audio is transcribed with {DISPLAY[TRANSLATE_MODEL]}")
        det = DEFAULT_MODEL if fb == COHERE else fb
        return Route(worker_id_for(wrow, PARAKEET), fb, worker_id_for(wrow, fb), False, det, worker_id_for(wrow, det),
                     note)

    @staticmethod
    def _chunk_windows(pcm: str, sa: int, sb: int) -> list[tuple[int, int]]:
        """Up to PARAKEET_CHECK_WINDOWS `(start, n)` windows of <= 30 s that start on speech inside the chunk (review
        W4): the first voiced second at or after the chunk's start (and, for a chunk over 90 s, after 1/3 and 2/3 of
        it), never overlapping, so a silent tail cannot push English to Whisper. Reads 1-s levels from the file
        (memory-mapped); a chunk with no voiced second gets one window at its start."""
        total = max(0, sb - sa)
        n = min(total, PARAKEET_CHECK_SAMPLES)
        secs = total // SAMPLE_RATE
        if secs < 2:
            return [(sa, n)]
        total = min(total, max(0, os.path.getsize(pcm) // 4 - sa))     # never map past the file's end
        secs = total // SAMPLE_RATE
        if secs < 2:
            return [(sa, min(n, total))]
        a = np.memmap(pcm, dtype="<f4", mode="r", offset=sa * 4, shape=(total,))
        lv = np.array([float(np.sqrt(np.mean(np.square(a[i * SAMPLE_RATE:(i + 1) * SAMPLE_RATE]))))
                       for i in range(secs)])
        del a
        thr = max(SPEECH_RMS_MIN, float(np.sort(lv)[len(lv) // 10]) * 4)
        voiced = np.flatnonzero(lv > thr)
        if not len(voiced):
            return [(sa, n)]
        anchors = [0] if total <= PARAKEET_CHECK_MULTI_SAMPLES else [secs * k // PARAKEET_CHECK_WINDOWS
                                                                    for k in range(PARAKEET_CHECK_WINDOWS)]
        out: list[tuple[int, int]] = []
        for anchor in anchors:
            hit = voiced[voiced >= anchor]
            if not len(hit):
                continue
            start = min(max(0, int(hit[0]) * SAMPLE_RATE - SAMPLE_RATE // 2), max(0, total - n))
            if out and start < out[-1][0] + out[-1][1] - sa:
                continue                                     # never overlap the previous window
            out.append((sa + start, min(n, total - start)))
        return out or [(sa, n)]

    async def _check_chunk(self, route: Route, client, pcm: str, sa: int, sb: int, wrow,
                           audio_s) -> tuple[float | None, dict[str, float]]:
        """`(p_en, probs)` for one chunk: Whisper's own language probabilities (the fallback model, no prompt)
        averaged over the chunk's windows. `p_en` is the raw `language_probs["en"]` (0 when the worker listed
        other languages only) and None when no window carried probabilities at all: nothing is guessed then, and
        the chunk never goes to Parakeet. A 507 / unreachable worker propagates (requeue, as for a chunk)."""
        # (WorkerModelNotInstalled is a WorkerError: a fallback that was deleted mid-job counts as a failed window here;
        # the chunk then goes to the fallback and fails there with the "isn't downloaded" message, never silently.)
        sums: dict[str, float] = {}
        seen = 0
        windows = await asyncio.to_thread(self._chunk_windows, pcm, sa, sb)
        failed = 0
        for start, n in windows:
            try:
                det = await self._guarded(wrow, route.detect, audio_s,
                                          lambda: client.detect(pcm, start * 4, n * 4, model=route.detect))
            except (WorkerOffline, WorkerAuthError, WorkerBusy, WorkerModelMissing, WorkerVramInsufficient):
                raise
            except WorkerError as e:
                failed += 1
                log.warning("Parakeet check: the worker failed on one language window (%s)", e)
                continue
            probs = det.get("probs") if isinstance(det, dict) else None
            if not isinstance(probs, dict) or not probs:
                continue
            seen += 1
            for lg, v in probs.items():
                sums[lg] = sums.get(lg, 0.0) + float(v or 0.0)
        if not seen:
            log.warning("Parakeet check: no usable probabilities (%d of %d window(s) failed)", failed, len(windows))
            return None, {}
        avg = {lg: v / seen for lg, v in sums.items()}
        return avg.get("en", 0.0), avg

    async def _route_chunk(self, route: Route, client, pcm: str, sa: int, sb: int, wrow, audio_s, lang_req: str,
                           language: str | None, lean: str, restricted: bool) -> ChunkRoute:
        """Where one chunk runs (P11). Chosen English: Parakeet, no check. Chosen anything else, or a job vote for
        another language: the fallback (`not_english`). Otherwise the chunk is checked: Parakeet only when the
        averaged P(en) is at least PARAKEET_MIN_EN_PROB and English is also the language the job settled on (or, with
        none settled, the chunk's own best). A worker that cannot run Parakeet: the fallback (`unavailable`)."""
        fb_key = route.fallback_key
        probs: dict = {}                                     # filled by the chunk's check below

        def fallback(lang, reason):
            if fb_key == COHERE and reason == "not_english" and lang in (None, "en"):
                # shortcut: one language per chunk, so a mostly-Arabic chunk that opens in English runs as Arabic and
                # the English part is garbled; upgrade to sub-chunk routing if mixed chunks matter
                lang = ("ar" if restricted or not probs       # the console is ar/en only: not English means Arabic
                        else max((lg for lg in probs if lg != "en"), key=probs.get, default="ar"))
            if fb_key == COHERE and lang and lang not in LANGUAGES[COHERE]:      # Cohere can't read it: Large-v3
                return ChunkRoute(TRANSLATE_MODEL, worker_id_for(wrow, TRANSLATE_MODEL), lang, reason)
            if fb_key == COHERE and (sb - sa) / SAMPLE_RATE < COHERE_MIN_SEC:    # weak on short clips: Turbo
                return ChunkRoute(DEFAULT_MODEL, route.detect, lang, reason)
            return ChunkRoute(fb_key, route.fallback, lang, reason)

        if route.parakeet is None:
            if language is None and (restricted or fb_key == COHERE):   # as a Whisper job; Cohere needs a language
                language = await self._chunk_language(client, pcm, sa, sb, route.detect, wrow, audio_s, lean)
            return fallback(language, "unavailable")
        if lang_req != "auto":
            return (ChunkRoute(PARAKEET, route.parakeet, "en") if language == "en"
                    else fallback(language, "not_english"))
        if route.unchecked:                                  # nothing to check with: the job says it is probably English
            return ChunkRoute(PARAKEET, route.parakeet, "en")
        if language is not None and language != "en":
            return fallback(language, "not_english")
        p_en, probs = await self._check_chunk(route, client, pcm, sa, sb, wrow, audio_s)
        if language is not None:
            # QA W1: the job vote said English, but this chunk's own check may strongly say something else (a
            # bilingual file). Then the chunk is decoded in ITS language — never forced to the job's. The console's
            # ar/en restriction holds; /v1 and MCP may name any language.
            pool = {lg: probs.get(lg, 0.0) for lg in (AUTO_LANGS if restricted else probs)}
            best = max(pool, key=pool.get) if pool else None
            if best and best != language and pool[best] >= PARAKEET_MIN_EN_PROB:
                return fallback(best, "not_english")
        if language is None:
            if restricted:                                   # ar/en only, by the same probabilities (else the job's lean)
                votes = {lg: probs.get(lg, 0.0) for lg in AUTO_LANGS}
                chunk_lang = max(AUTO_LANGS, key=lambda lg: votes[lg]) if sum(votes.values()) > 0 else lean
            else:
                chunk_lang = max(probs, key=probs.get) if probs else None   # any language, or let the worker decide
            is_en = chunk_lang == "en"
        else:
            chunk_lang, is_en = language, True
        if p_en is not None and p_en >= PARAKEET_MIN_EN_PROB and is_en:
            return ChunkRoute(PARAKEET, route.parakeet, "en")
        if p_en is None:
            log.warning("Parakeet check: no language probabilities for a chunk — it runs on %s (%s)", fb_key,
                        "not_english")
        return fallback(chunk_lang if restricted or language is not None else None, "not_english")

    def _note_chunk(self, job_id: str, wrow, probe, route: Route, chunk: ChunkRoute, chunk_sec: float,
                    terms: list[str], has_prompt: bool) -> None:
        """Record where a finished chunk ran: `model_parts`, the dominant `model`, and the derived fields."""
        r = self.store.row(job_id)
        parts = json.loads(r["model_parts"] or "[]") if r is not None else []
        part = next((p for p in parts if p["model"] == chunk.key), None)
        if part is None:
            part = {"model": chunk.key, "audio_sec": 0.0, "chunks": 0}
            parts.append(part)
        part["audio_sec"] = round(part["audio_sec"] + chunk_sec, 3)
        part["chunks"] += 1
        fields: dict = {"model_parts": json.dumps(parts)}
        if chunk.reason and not r["fallback_reason"]:
            fields["fallback_reason"] = chunk.reason
            if not r["model_note"]:
                fields["model_note"] = (f"{DISPLAY[COHERE]} can't read {chunk.language} — transcribed with "
                                        f"{DISPLAY[TRANSLATE_MODEL]}" if route.fallback_key == COHERE
                                        and chunk.key == TRANSLATE_MODEL else fallback_note(chunk.reason, chunk.key))
        self.store.update(job_id, **fields)
        self._sync_parts(job_id, wrow, probe, route, terms, has_prompt)

    def _sync_parts(self, job_id: str, wrow, probe, route: Route, terms: list[str], has_prompt: bool,
                    final: bool = False) -> None:
        """Derive from `model_parts`: `model` = the one that transcribed the most audio, `vocab_used` = none when
        everything ran on Parakeet, `vocab_skipped` when any Parakeet chunk dropped a prompt that existed. Safe to
        call again on a resumed job."""
        r = self.store.row(job_id)
        parts = json.loads(r["model_parts"] or "[]") if r is not None else []
        fields: dict = {}
        if parts:
            top = max(parts, key=lambda p: p["audio_sec"])["model"]
            fields.update(model=used_name(wrow, top), transcribed_by=machine_label(wrow, probe, DISPLAY[top]))
        elif final:                                          # every chunk was silent: say what it would have run on
            top = PARAKEET if route.parakeet else route.fallback_key
            fields.update(model=used_name(wrow, top), transcribed_by=machine_label(wrow, probe, DISPLAY[top]))
        keys = {p["model"] for p in parts}
        if parts or final:
            fields["vocab_used"] = json.dumps([] if not any(PROMPTABLE[k] for k in keys) else terms, ensure_ascii=False)
        fields["vocab_skipped"] = (VOCAB_SKIPPED_NO_PROMPT if PARAKEET in keys and has_prompt else
                                   COHERE_VOCAB_SKIPPED if COHERE in keys and has_prompt else None)
        if r is not None and r["fallback_reason"] and not r["model_note"]:
            ran = next((p["model"] for p in parts if p["model"] != PARAKEET), route.fallback_key)   # what really ran
            fields["model_note"] = fallback_note(r["fallback_reason"], ran)
        self.store.update(job_id, **fields)

    def _settle_language(self, job_id: str, chunk_langs: list[tuple[str, float]]) -> None:
        """BUG-10: an unsure + Auto job's language is the majority of what its chunks were transcribed in, weighted
        by their duration, so it matches the transcript (not the first chunk's guess)."""
        weight: dict[str, float] = {}
        for lang, sec in chunk_langs:
            weight[lang] = weight.get(lang, 0.0) + sec
        best = max(weight, key=lambda lg: (weight[lg], lg == "ar"))
        self.store.update(job_id, language_detected=best)
        self.publish(job_id)

    @staticmethod
    def _window_votes(det: dict) -> dict[str, float]:
        """What one detection window says about ar and en: the worker's own probabilities when it sent them,
        else its (language, probability) pair when that is confident, else a small vote for an unverified
        ar/en guess, else nothing."""
        probs = det.get("probs")
        if isinstance(probs, dict) and probs:
            return {lg: float(probs.get(lg) or 0.0) for lg in AUTO_LANGS}
        lang, prob = det.get("language"), det.get("probability")
        if lang not in AUTO_LANGS:
            return {}
        if prob is None:
            return {lang: DETECT_UNVERIFIED_WEIGHT}
        return {lang: float(prob)} if prob >= DETECT_MIN_PROB else {}

    @staticmethod
    def _window_lean(det: dict) -> dict[str, float]:
        """Like `_window_votes` but without the confidence gate: what a window leans towards between ar and en
        (the unsure fallback's evidence, never enough to decide on its own)."""
        probs = det.get("probs")
        if isinstance(probs, dict) and probs:
            return {lg: float(probs.get(lg) or 0.0) for lg in AUTO_LANGS}
        lang, prob = det.get("language"), det.get("probability")
        if lang not in AUTO_LANGS:
            return {}
        return {lang: DETECT_UNVERIFIED_WEIGHT if prob is None else float(prob)}

    @staticmethod
    def decide_language(votes: dict[str, float], windows: int) -> str | None:
        """ar or en when the summed votes are clear, else None (unsure)."""
        total = sum(votes.values())
        if windows <= 0 or total / windows < DETECT_MIN_MASS:
            return None
        best = max(AUTO_LANGS, key=lambda lg: votes.get(lg, 0.0))
        return best if votes.get(best, 0.0) / total >= DETECT_MIN_SHARE else None

    async def _chunk_language(self, client, pcm: str, sa: int, sb: int, model: str | None, wrow, audio_s,
                              lean: str) -> str:
        """W6: the language of one chunk when the job vote was unsure and Settings says Auto: Arabic or English by the
        worker's own probabilities on the chunk's first ~30 s, else the job's leaning. Never anything else."""
        n = min(sb - sa, DETECT_WINDOW_SAMPLES)
        try:
            det = await self._guarded(wrow, model, audio_s, lambda: client.detect(pcm, sa * 4, n * 4, model=model))
        except (WorkerOffline, WorkerAuthError, WorkerBusy, WorkerModelMissing, WorkerVramInsufficient):
            raise
        except WorkerError as e:
            log.warning("chunk language detection failed (%s); using %s", e, lean)
            return lean
        leaning = self._window_lean(det)
        return max(AUTO_LANGS, key=lambda lg: leaning.get(lg, 0.0)) if sum(leaning.values()) > 0 else lean

    async def _detect(self, job_id: str, client, sources: list[str], model: str | None, wrow,
                      audio_s) -> tuple[str | None, str]:
        """`(language, lean)`: ar | en by a vote over several speech windows, else the Settings default language,
        else None (every chunk detects for itself, restricted to ar/en). `lean` is the better of ar/en on the
        votes (en when there is no evidence). A 507 or an unreachable worker propagates (requeue); the job's
        `language_source` is only written once there is an answer."""
        votes = dict.fromkeys(AUTO_LANGS, 0.0)
        leaning = dict.fromkeys(AUTO_LANGS, 0.0)
        windows = 0
        for pcm in sources:
            for start, n in await asyncio.to_thread(speech_windows, pcm):
                try:
                    det = await self._guarded(wrow, model, audio_s,
                                              lambda: client.detect(pcm, start * 4, n * 4, model=model))
                except (WorkerOffline, WorkerAuthError, WorkerBusy, WorkerModelMissing, WorkerVramInsufficient):
                    raise                                    # requeue as for a chunk
                except WorkerError as e:
                    log.warning("job %s: language detection failed on one window (%s)", job_id, e)
                    continue
                windows += 1
                for lg, v in self._window_votes(det).items():
                    votes[lg] += v
                for lg, v in self._window_lean(det).items():
                    leaning[lg] += v
        lang = self.decide_language(votes, windows)
        lean = max(AUTO_LANGS, key=lambda lg: (leaning[lg], lg == "en"))
        unsure = lang is None
        if lang:
            log.info("job %s: detected %s over %d window(s) (ar %.2f, en %.2f)", job_id, lang, windows,
                     votes["ar"], votes["en"])
        else:
            fallback = self._default_language()
            log.warning("job %s: language detection unsure over %d window(s) (ar %.2f, en %.2f); using %s",
                        job_id, windows, votes["ar"], votes["en"],
                        fallback or "auto-detection per chunk")
            lang = fallback
        self.store.update(job_id, language_source="detected", language_confidence="unsure" if unsure else None,
                          **({"language_detected": lang} if lang else {}))
        if lang:
            self.publish(job_id)
        return lang, lean

    def _default_language(self) -> str | None:
        """The Settings default language when it is Arabic or English (the unsure fallback), else None."""
        try:
            value = self.default_language()
        except Exception:                                    # noqa: BLE001 - a broken setting read is "auto"
            log.warning("could not read the default language", exc_info=True)
            return None
        return value if value in AUTO_LANGS else None

    # --- BUG-11: a 507 is retried once after GPU sharing freed what it may, then the job waits and requeues ---
    async def _guarded(self, wrow, model, audio_s, call):
        """`await call()`; on a 507 free what GPU sharing allows and call once more (a second 507 propagates)."""
        try:
            return await call()
        except WorkerVramInsufficient as first:
            log.warning("worker %s: not enough GPU memory (need %s MB, %s MB free) — freeing and retrying once",
                        wrow["name"], first.need_mb, first.free_mb)
            if model and self.gpu_share is not None and not is_cloud(wrow):
                try:
                    await self.gpu_share.prepare_speech(worker_id=wrow["id"], model_id=model,
                                                        task="transcription", audio_s=audio_s,
                                                        short_by=(first.need_mb, first.free_mb))
                except Exception:                            # noqa: BLE001 - a decision is never a reason to fail
                    log.warning("gpu share: the decision after a 507 failed", exc_info=True)
            return await call()

    @staticmethod
    def gpu_note(e: WorkerVramInsufficient, model: str | None) -> str:
        """The job's error text for a 507: the numbers, who holds the card, what to do. No address, no content."""
        what = f" for {model}" if model else ""
        nums = (f"needs {e.need_mb} MB, {e.free_mb} MB free" if e.need_mb is not None and e.free_mb is not None
                else "not enough free memory")
        holders = e.holders_text()
        return (f"Not enough GPU memory{what}: {nums}" + (f"; the card is held by {holders}" if holders else "")
                + ". Unload a model on the GPU (LM Studio, or the voice model) to let it run")

    async def _vram_wait(self, job_id: str, e: WorkerVramInsufficient, model: str | None) -> bool:
        """After the retry also failed: True = requeued (PCM kept, the note shown as the job's error), False =
        failed for good (waited `VRAM_REQUEUE_MAX_SEC`)."""
        now = time.monotonic()
        since = self._vram_since.setdefault(job_id, now)
        note = self.gpu_note(e, model)
        waited = now - since
        if waited >= VRAM_REQUEUE_MAX_SEC:
            self._fail(job_id, f"{note}. Tried for {waited / 60:.0f} min.")
            return False
        self._vram_tries[job_id] = self._vram_tries.get(job_id, 0) + 1
        self._requeue(job_id, note)
        self.store.update(job_id, error=note[:1000])
        self.publish(job_id)
        return True

    def _vram_backoff(self, job_id: str) -> float:
        tries = self._vram_tries.get(job_id, 1)
        return min(VRAM_BACKOFF_CAP_SEC, self.retry_sec * 2 ** (tries - 1))

    async def _watchdog_restart(self, wrow, client, job_id: str, reason: str) -> None:
        """Ask the native worker to exit (POST /shutdown); worker/supervisor.sh starts a fresh one. If it can't even
        answer, the supervisor kills it after 3 failed /health checks. The job is requeued by the caller and resumes
        from its last finished chunk."""
        log.error("watchdog: job %s on %s: %s -> restarting the worker", job_id, wrow["name"], reason)
        self.pool.restarts.requested(wrow["id"], f"watchdog: {reason} (job {job_id})")
        try:
            await client.shutdown()
        except WorkerError as e:
            log.warning("watchdog: /shutdown failed (%s); the supervisor restarts a wedged worker", e)

    async def _track_progress(self, job_id: str, task: asyncio.Task, t0: float, done_sec: float, chunk_sec: float,
                              total_sec: float, health_client=None) -> None:
        """Progress = finished-chunk audio / total, plus an estimate (capped at 95 %) inside the current chunk.
        With `health_client` (native workers) /health is polled every 10 s; 3 failures in a row = stall."""
        speed = self.store.speed()
        expected = chunk_sec / speed if speed > 0 else None
        fails, last_check = 0, time.monotonic()
        while not task.done():
            await asyncio.wait({task}, timeout=1.0)
            if task.done():
                break
            if health_client is not None and time.monotonic() - last_check >= HEALTH_EVERY_SEC:
                last_check = time.monotonic()
                try:
                    await health_client.health()
                    fails = 0
                except WorkerError:
                    fails += 1
                    if fails >= HEALTH_MAX_FAILS:
                        task.cancel()
                        raise WorkerStalled(f"/health failed {fails}x in a row during the job")
            if not expected or total_sec <= 0:
                continue
            est = min(PROGRESS_CAP, (time.monotonic() - t0) / expected) * chunk_sec
            remaining = total_sec - done_sec - est
            self.store.update(job_id, progress=round(min(0.99, (done_sec + est) / total_sec), 4),
                              eta_sec=round(max(0.0, remaining / speed), 1))
            self.publish(job_id)

    def _finish_cancel(self, job_id: str) -> None:
        self._cancel.discard(job_id)
        self._forget_vram(job_id)
        if self.store.row(job_id):
            self.store.update(job_id, status="cancelled", finished_at=now_iso(), eta_sec=None)
            self.publish(job_id)
        self._resolve(job_id)

    def _complete(self, job_id: str) -> None:
        self._forget_vram(job_id)
        self.store.finish(job_id)
        r = self.store.row(job_id)
        log.info("job %s done: %.1fs audio in %.1fs (%sx), %d segments, %d chunk(s)", job_id, r["audio_sec"],
                 r["processing_sec"] or 0, r["speed_x"], r["segment_count"], r["chunks_total"] or 0)
        if (self.retention_days() == 0 and not r["parent_id"] and job_id not in self._held
                and not (self.keep_audio_for is not None and self.keep_audio_for(r))):
            remove_file(r["audio_path"])
            self.store.update(job_id, audio_available=0)
        self.publish(job_id)
        self._resolve(job_id)
        if self.on_complete is not None:
            self.on_complete(job_id)
