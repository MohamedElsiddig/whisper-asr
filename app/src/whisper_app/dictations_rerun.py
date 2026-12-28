"""P8.1 S2: re-transcribe and re-clean a dictation entry from the console (docs/API-CONTRACT.md "Re-transcribe",
"Re-run clean-up").

Re-transcribe makes a new job from the stored audio on a **local** worker (`Services.retry` with a `model`), in the
background, and only when it succeeds the entry points to it and the old job (and its audio) is deleted — a failed
run leaves the entry as it was with `steps.retranscribe` failed. Nothing is pasted anywhere. A translate entry
re-runs its translation with the same target (English: the `/audio/translations` order via `translate_audio`;
another target: the `/v1/text/translate` prompt). Re-clean runs the GS-3 internals on the entry's text.

No text is logged (lengths only); the text models used are the local ones (a cloud source is refused as in GS-3).
"""
import asyncio
import json
import logging
import os
from types import SimpleNamespace

from .audio_translate import TranslateFailed, translate_audio
from .dictation_edit import EditRequest, edit
from .dictation_cleanup import AUTO, CLOUD_REFUSED, NO_MODEL_MESSAGE, STYLES, CleanupRequest, cleanup
from .dictations import DictationError, cap_text, scrub
from .ids import now_iso
from .jobs import TASK_TRANSCRIBE
from .models import (COHERE, COHERE_MIN_SEC, DEFAULT_MODEL, TURBO_AR, ModelInvalid, check_model, job_default, retired,
                     supports, turbo_ar_translate_message, worker_id_for)
from .services import IngestError
from .translate import TranslateRequest, translate
from .workers import is_cloud

log = logging.getLogger(__name__)
WAIT_SEC = 12 * 3600
DEFAULT_STYLE = "light"


def _shim(svc):
    """The request object the GS-3 handlers read (only `request.app.state.services`), for a call made by the app."""
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(services=svc)))


def _body(result) -> tuple[dict | None, dict | None]:
    """(answer, error) of a translate / clean-up handler's return value. The error is `{status, code, message}`."""
    if hasattr(result, "status_code") and hasattr(result, "body"):
        body = json.loads(result.body)
        if result.status_code < 400:
            return body, None
        code = body.get("code") or {409: "no_text_model", 502: "model_failed", 504: "timeout"}.get(
            result.status_code, "bad_request")
        return None, {"status": result.status_code, "code": code, "message": scrub(body.get("error"))}
    return result, None


def _text_model_ready(svc) -> None:
    ready, _reason = svc.text_models.ready()
    if not ready:
        raise DictationError(409, "no_text_model", NO_MODEL_MESSAGE)
    if svc.text_models.config()["source"] == "cloud":
        raise DictationError(409, "no_text_model", CLOUD_REFUSED)


def _last_style(steps: dict) -> str:
    """The style the last clean-up used. A call that was `auto` stays `auto`, so it re-resolves from the entry's app
    with the current rules (a resolved `off` is never replayed as a style)."""
    step = steps.get("cleanup") or {}
    if step.get("auto") or step.get("style") == "off":
        return AUTO
    style = step.get("style")
    return style if style in STYLES else DEFAULT_STYLE


def _wire(e: IngestError) -> DictationError:
    return DictationError(e.status, e.code or "bad_request", str(e))


# ---------------------------------------------------------------- re-clean
async def reclean(svc, entry_id: str, style: str | None, timeout_sec) -> dict:
    d = svc.dictations
    r = d.row(entry_id)
    if r is None:
        raise DictationError(404, "not_found", "dictation not found")
    if d.is_running(r):
        raise DictationError(409, "running", "this dictation is still being transcribed")
    if r["mode"] in ("edit", "assistant"):
        raise DictationError(409, "mode_unsupported", f"an {r['mode']} entry has nothing to clean up")
    view = d.view_one(entry_id)
    text = (view["text"]["translated"] or view["text"]["spoken"]) if view else None
    if not text:
        raise DictationError(409, "no_text", "this dictation has no text to clean up")
    style = style or _last_style(d.steps(r))
    language = view["language"] if view and view["language"] in ("ar", "en") else None
    result = await cleanup(_shim(svc), CleanupRequest(text=text, style=style, language=language,
                                                      timeout_sec=timeout_sec), entry=r)   # `auto`: the entry's app
    ok, err = _body(result)
    if err is not None:
        raise DictationError(err["status"], err["code"], err["message"] or "clean-up failed")
    d.note_cleanup(entry_id, ok, None)
    return d.view_one(entry_id)


# ---------------------------------------------------------------- re-run edit
async def reedit(svc, entry_id: str, instruction: str | None) -> dict:
    """Run the edit again on the stored original, with the stored instruction or a new one. The result replaces
    `edited_text` and `steps.edit`; nothing is pasted anywhere."""
    d = svc.dictations
    r = d.row(entry_id)
    if r is None:
        raise DictationError(404, "not_found", "dictation not found")
    if r["mode"] != "edit":
        raise DictationError(409, "mode_unsupported", "only an edit entry can be re-run")
    if d.is_running(r):
        raise DictationError(409, "running", "this dictation is still being transcribed")
    if not r["selection_text"]:
        raise DictationError(409, "original_gone", "the original text was not stored")
    view = d.view_one(entry_id)
    used = " ".join((instruction or "").split()) or (view["text"]["spoken"] if view else None)
    if not used:
        raise DictationError(422, "instruction_required", "this edit has no instruction to run")
    result = await edit(_shim(svc), EditRequest(text=r["selection_text"], instruction=used), entry=r)
    ok, err = _body(result)
    if err is not None:
        raise DictationError(err["status"], err["code"], err["message"] or "edit failed")
    d.note_edit(entry_id, None, ok, None, instruction=used, replace=True)
    return d.view_one(entry_id)


# ---------------------------------------------------------------- re-transcribe
async def _default_model(svc, entry_id: str, worker_id: str | None) -> str:
    """No model picked (or a retired one named): Cohere when the take is long enough for it and the target worker has
    it, else Turbo (owner 28 Dec). A missing entry or job answers Turbo; the caller reports it."""
    r = svc.dictations.row(entry_id)
    job = svc.store.row(r["job_id"]) if r is not None else None
    if job is None or (job["audio_sec"] is not None and job["audio_sec"] < COHERE_MIN_SEC):
        return DEFAULT_MODEL
    row = svc.pool.target(worker_id or job["worker_req"])
    if row is None:
        return DEFAULT_MODEL
    await svc.pool.probe(row)
    row = svc.workers.row(row["id"]) or row
    if supports(row, COHERE) and await svc.pool.model_installed(row, worker_id_for(row, COHERE)) is not False:
        return COHERE
    return DEFAULT_MODEL


async def retranscribe(svc, entry_id: str, *, model: str | None, language: str | None, worker_id: str | None,
                       do_cleanup: bool, style: str | None) -> dict:
    """Start a re-transcribe; returns the entry (`steps.retranscribe.status: running`). The run finishes in the
    background (`_finish`)."""
    d = svc.dictations
    picked = bool(model) and not retired(model)
    # before the is_running check: nothing may await between that check and marking the entry running
    default = None if picked else await _default_model(svc, entry_id, worker_id)
    r = d.row(entry_id)
    if r is None:
        raise DictationError(404, "not_found", "dictation not found")
    if d.is_running(r):
        raise DictationError(409, "running", "this dictation is still being transcribed")
    job = svc.store.row(r["job_id"])
    if job is None:
        raise DictationError(404, "not_found", "dictation not found")
    if not job["audio_available"] or not job["audio_path"] or not os.path.exists(job["audio_path"]):
        raise DictationError(409, "audio_gone", "the audio was deleted by retention")
    if worker_id:
        w = svc.workers.row(worker_id)
        if w is None or not w["enabled"]:
            raise DictationError(422, "unknown_worker", f"unknown or disabled worker: {worker_id}")
        if is_cloud(w):
            raise DictationError(422, "cloud_not_allowed", "dictations always run on a local worker")
    if do_cleanup and r["mode"] in ("edit", "assistant"):
        raise DictationError(409, "mode_unsupported", f"an {r['mode']} entry has nothing to clean up")
    if do_cleanup:
        _text_model_ready(svc)
    try:
        chosen = default or check_model(model, job_default(svc.runtime_settings()["final_model"]), allow_ar=True,
                                        allow_cohere=True)
    except ModelInvalid as e:
        raise DictationError(422, "bad_model", str(e)) from e
    if r["mode"] == "translate" and chosen == TURBO_AR:
        raise DictationError(409, "task_unsupported", turbo_ar_translate_message())   # the dialect model can't translate
    steps = d.steps(r)
    use_style = style or _last_style(steps)
    # Marked running BEFORE the await below, with no await since the is_running check: a second POST (or a clear)
    # now sees it, so two requests can never both create a job.
    d.set_steps(entry_id, retranscribe={"status": "running", "at": now_iso(), "model": chosen})
    try:
        # the new job is a plain transcription whatever the old job's task became (a translate entry is
        # re-transcribed first and translated after); Retry's own checks run for the chosen model
        new = await svc.retry(job["id"], language=language, worker_id=worker_id, model=chosen,
                              task=TASK_TRANSCRIBE, explicit=picked)
    except BaseException as e:
        d.set_steps(entry_id, retranscribe=steps.get("retranscribe"))       # nothing started: back to what it was
        if isinstance(e, IngestError):
            raise _wire(e) from e
        raise
    svc.runner.hold_audio(new["id"])            # a translate entry may need the audio again after transcription
    d.set_steps(entry_id, retranscribe={"status": "running", "at": now_iso(), "model": chosen, "job_id": new["id"]})
    task = asyncio.create_task(_finish(svc, entry_id, new["id"], chosen, do_cleanup, use_style),
                               name=f"dictation-rerun-{entry_id}")
    d.tasks.add(task)
    task.add_done_callback(d.tasks.discard)
    return d.view_one(entry_id)


async def _finish(svc, entry_id: str, new_id: str, model: str, do_cleanup: bool, style: str) -> None:
    d = svc.dictations
    try:
        await _run(svc, entry_id, new_id, model, do_cleanup, style)
    except asyncio.CancelledError:                          # the app is stopping; recover() settles the entry
        raise
    except Exception as e:                                  # noqa: BLE001 - the entry must always record an end
        log.warning("dictation re-transcribe crashed (%s)", type(e).__name__)
        _failed(svc, entry_id, new_id, model, "error", f"the re-transcribe failed ({type(e).__name__})")
    finally:
        svc.runner.release_audio(new_id)


def _failed(svc, entry_id: str, new_id: str, model: str, code: str, message: str) -> None:
    """The old job and text stay; the new job goes."""
    if svc.store.row(new_id) is not None:
        svc.delete(new_id)
    svc.dictations.set_steps(entry_id, retranscribe={"status": "failed", "at": now_iso(), "model": model,
                                                     "code": code[:60], "error": scrub(message)})


async def _run(svc, entry_id: str, new_id: str, model: str, do_cleanup: bool, style: str) -> None:
    d = svc.dictations
    job = await svc.runner.wait_terminal(new_id, WAIT_SEC)
    if job is None:
        return _failed(svc, entry_id, new_id, model, "deleted", "the new job was deleted")
    if job["status"] != "done":
        return _failed(svc, entry_id, new_id, model, job.get("error_code") or job["status"],
                       job.get("error") or f"job {job['status']}")
    entry = d.row(entry_id)
    if entry is None:                                       # the entry was deleted meanwhile: nothing to update
        svc.delete(new_id)
        return
    steps = {"transcribe": {k: v for k, v in {
        "status": "ok", "at": now_iso(), "sec": job.get("processing_sec"), "model": job.get("model"),
        "language": job.get("language"), "worker": job.get("worker_label")}.items() if v is not None}}
    if (paste := d.steps(entry).get("paste")) is not None:
        steps["paste"] = paste                              # what happened to the first take stays true
    if entry["mode"] == "edit" and (edit_step := d.steps(entry).get("edit")) is not None:
        steps["edit"] = edit_step                           # the instruction is new; the edit is not re-run
    if entry["mode"] == "assistant" and (a_step := d.steps(entry).get("assistant")) is not None:
        steps["assistant"] = a_step                         # the command is new; the answer is not re-asked
    translated = None
    if entry["mode"] == "translate":
        try:
            translated = await _translate(svc, entry, job, steps)
        except TranslateFailed as e:
            return _failed(svc, entry_id, new_id, model, e.code or str(e.status), str(e))
        except DictationError as e:
            return _failed(svc, entry_id, new_id, model, e.code, str(e))
    old = d.row(entry_id)
    if old is None:
        svc.delete(new_id)
        return
    old_job = old["job_id"]
    text, cut = cap_text(translated)
    d._write(entry_id, steps={**steps, "retranscribe": {"status": "ok", "at": now_iso(), "model": model}},
             job_id=new_id, translated_text=text, cleaned_text=None, truncated=int(cut))
    if old_job != new_id:
        svc.delete(old_job)                                 # its audio goes with it
    if do_cleanup:
        await _clean_after(svc, entry_id, style)


async def _translate(svc, entry, job: dict, steps: dict) -> str | None:
    """The translate entry's text from the new transcription. English: the audio-translate order (the job becomes
    the English, its transcript kept as `source_text`). Another target: the translate prompt on the transcript."""
    target = entry["target"] or "en"
    if target == "en":
        await translate_audio(svc, job)                 # TranslateFailed: the caller removes the new job
        refreshed = svc.store.public(job["id"])
        steps["translate"] = {"status": "ok", "at": now_iso()}
        note = (refreshed or {}).get("model_note")
        steps["translate"]["path"] = ("already_english" if note == "already English"
                                      else "whisper_large_v3" if (note or "").startswith(
                                          ("translated by Whisper", "text model couldn't")) else "text_model")
        return None                                         # English-target text is the job's segments
    spoken = " ".join(s["text"].strip() for s in svc.store.segments(job["id"]) if s["text"].strip())
    if not spoken:
        raise DictationError(422, "no_text", "the new transcription has no text to translate")
    source = job.get("language") if job.get("language") in ("ar", "en") else None
    result = await translate(_shim(svc), TranslateRequest(text=spoken, target=target, source=source))
    ok, err = _body(result)
    if err is not None:
        raise DictationError(err["status"], err["code"], err["message"] or "translation failed")
    steps["translate"] = {"status": "skipped" if ok.get("skipped") else "ok", "at": now_iso(),
                          **({"model": ok["model"]} if ok.get("model") else {}),
                          **({} if ok.get("skipped") else {"path": "text_model"})}
    return ok["text"]


async def _clean_after(svc, entry_id: str, style: str) -> None:
    """`cleanup: true` on a re-transcribe: the clean-up of the new text. Its failure never undoes the re-transcribe."""
    d = svc.dictations
    view = d.view_one(entry_id)
    text = (view["text"]["translated"] or view["text"]["spoken"]) if view else None
    if not text:
        return
    language = view["language"] if view["language"] in ("ar", "en") else None
    result = await cleanup(_shim(svc), CleanupRequest(text=text, style=style, language=language),
                           entry=d.row(entry_id))
    ok, err = _body(result)
    if err is not None:
        d.note_cleanup(entry_id, None, {"code": err["code"], "error": err["message"]})
    else:
        d.note_cleanup(entry_id, ok, None)
