"""P5 S10: the glue between the call state machine (`dictate_core.CallMachine`) and the world — a 1 s tick, the 2 s
pactl poll, the two pw-record streams, the consent notice, the calendar, the upload and the calls kept on disk. The
Mac's DictateUI/CallController.swift, with every source injected so the tests run it with fakes.

Main-loop discipline (like `controller.TakeController`): public methods run on the main loop; pactl, the network and
the upload run in `spawn`ed threads that hand their result back through `scheduler.idle`. `view()` is the one dict the
pill, the card, the tray and the Calls page read; `take.changed()` follows every step. Nothing here logs a call title,
an attendee or audio.
"""
from __future__ import annotations

import dataclasses
import datetime
import math
import os
import time

import dictate_core as core

from . import conf, server_url

# The approved #79-8 wording, the same English as the server's /api/consent text.en.
CONSENT_TEXT = ("Recording other people? Tell everyone on the call or in the room that you're recording, and get their "
                "OK before you start. Recording laws differ by country and state — in some places everyone has to "
                "agree. A reminder, not legal advice. Shown once; dictation never asks.")
OPEN_STATES = ("prompt", "notice", "recording", "callEnded")


def _bar(db) -> float:
    """-60..0 dBFS -> 0..1 (the Mac's levels())."""
    return 0.0 if db is None else max(0.0, min(1.0, (db + 60.0) / 60.0))


def time_range(event) -> str | None:
    """`10:00–10:45` in this computer's time zone from the event's ISO start and end; None when either is missing."""
    try:
        start, end = (datetime.datetime.fromisoformat(str(event[k]).replace("Z", "+00:00")).astimezone()
                      for k in ("starts_at", "ends_at"))
    except (KeyError, TypeError, ValueError):
        return None
    return f"{start:%H:%M}–{end:%H:%M}"


class CallController:
    def __init__(self, take, *, scheduler, spawn, now=None, users=core.list_audio_users, recorder=core.CallRecording,
                 upload=core.upload_call, consent=core.consent_state, ack=core.acknowledge_consent,
                 calendar=core.calendar_now, keys=conf.meeting_keys, write_key=conf.write_key, root=None):
        self.take, self.scheduler, self._spawn = take, scheduler, spawn
        self._now = now or time.time
        self._users, self._recorder, self._upload = users, recorder, upload
        self._consent, self._ack, self._calendar = consent, ack, calendar
        self._keys, self._write_key = keys, write_key
        self.root = root or core.calls_dir()
        self.machine = core.CallMachine()
        self.rec = None
        self._timer = None
        self._ticks = 0
        self._polling = False
        self._last_users: list[dict] = []
        self._detect_available = True
        self._detect = True
        self._tap = "app"
        self._consent_needed = True          # until GET /api/consent says it was acknowledged
        self._levels = (0.0, 0.0)
        self._marks = 0
        self._pending = 0
        self._uploading: set[str] = set()
        self._dictating = False
        self._shown = "idle"
        self._stopping = False
        self._card_at = 0.0

    # -- lifecycle ---------------------------------------------------------------------------------------------
    def start(self) -> None:
        """The recovery list, then the 1 s tick. Never records, never asks the user anything."""
        self._sync_config()
        self._refresh_pending()
        self._timer = self.scheduler.timeout(1000, self._tick)

    def shutdown(self) -> None:
        """Quit: the streams stop, the folder stays and is offered again at the next launch."""
        self._stopping = True
        self.scheduler.cancel(self._timer)
        if self.rec is not None:
            self.rec.stop()
            self.rec = None

    # -- the one dict the UI reads -------------------------------------------------------------------------------
    def recording(self) -> bool:
        return self.machine.state in ("recording", "callEnded")

    def blocked(self) -> bool:
        """A `wak_` key can't upload (`/api/*` refuses it): nothing starts recording."""
        config = self.take.config
        return bool(config is not None and server_url.credential_kind(config.password) == "key")

    def view(self) -> dict:
        machine, now = self.machine, self._now()
        app = machine.app
        on_call = machine.state in ("recording", "callEnded")
        return {
            "state": machine.state,
            "app": {"id": app.id, "name": app.name, "is_browser": app.is_browser} if app else None,
            "title": machine.title,
            "when": time_range(machine.event),
            "elapsed": max(0.0, now - machine.started_at) if on_call else 0.0,
            "ended_for": max(0.0, now - machine.ended_since) if machine.state == "callEnded" else 0.0,
            "warning": machine.warning if machine.state == "recording" else None,
            "levels": self._levels if on_call else (0.0, 0.0),
            "marks": self._marks if on_call else 0,
            "consent_text": CONSENT_TEXT,
            "first_time": self._consent_needed,
            "cloud": (self.take.server or {}).get("jobs_cloud"),
            "blocked": self.blocked(),
            "reason": machine.reason if machine.state == "failed" else "",
            "job_url": machine.job_url if machine.state == "done" else "",
            "pending": self._pending,
            "detect": self._detect,
            "detect_available": self._detect_available,
        }

    # -- events in ---------------------------------------------------------------------------------------------
    def _sync_config(self) -> None:
        try:
            found = self._keys(self.take.credentials.path)
        except OSError as exc:
            self.take.log(f"call: could not read the meeting keys ({exc.__class__.__name__})")
            return
        self._detect, self._tap = found["detect"], found["tap"]
        self.machine.detect, self.machine.enabled = found["detect"], set(found["apps"])

    def _tick(self) -> bool:
        if self._stopping:
            return False
        try:
            self._tick_body()
        except Exception as exc:                            # noqa: BLE001 — an error must not stop the GLib timer for good
            self.take.log(f"call: tick failed ({exc.__class__.__name__})")
        return True

    def _tick_body(self) -> None:
        self._ticks += 1
        if self.recording():
            self._read_levels()
        if self._ticks % 2 == 0:
            self._sync_config()
            if (self._detect or self.recording()) and not self._polling:
                self._polling = True

                def work():
                    try:
                        found = self._users()
                    except Exception as exc:                # noqa: BLE001 — a poll never takes the app down
                        self.take.log(f"call: the audio poll failed ({exc.__class__.__name__})")
                        found = None
                    self.scheduler.idle(self._polled, found)

                self._spawn(work, "dictate-calls-poll")
                return
        self._step("tick")

    def _polled(self, found) -> None:
        self._polling = False
        if self._stopping:
            return
        if found is None:
            if self._detect_available:
                self.take.log("call: pactl did not answer; meeting detection needs pactl (pipewire-pulse)")
            self._detect_available = False
            self._step("tick")
            return
        self._detect_available = True
        self._last_users = found
        if self.rec is not None and self.machine.app is not None:
            mine = next((u for u in found if core.meeting_app_for(u["binary"], u["name"]) == self.machine.app), None)
            self.rec.retarget(mine["serials"] if mine else [])
        self._step("mic", users=[] if self.blocked() else found)     # a wak_ key can't record: no prompts either

    def _read_levels(self) -> None:
        if self.rec is None:
            return
        you, others = self.rec.levels()
        self._levels = (_bar(you), _bar(others))
        self._step("levels", you=-math.inf if you is None else you, others=-math.inf if others is None else others)

    def dictating(self, on: bool) -> None:
        """A take starts or ends: no prompt while dictating (the machine closes one that is open)."""
        if bool(on) != self._dictating:
            self._dictating = bool(on)
            self._step("dictating", value=self._dictating)

    def _step(self, ev: str, **data) -> None:
        # A `wak_` key can't upload: nothing starts recording (the prompt's Record is greyed too).
        if self.blocked() and (ev == "manual" or (ev == "answer" and data.get("answer") == "record")):
            return
        before = self.machine.state
        for effect in self.machine.step(ev, self._now(), **data):
            self._apply(effect)
        if self.machine.state in ("prompt", "notice") and before != self.machine.state:
            self._card_at = self._now()
        if self.machine.state != "idle" or self._shown != "idle":
            self._shown = self.machine.state
            self.take.changed()

    # -- effects out ---------------------------------------------------------------------------------------------
    def _apply(self, effect: str) -> None:
        name, _, arg = effect.partition(":")
        if name == "showPrompt":
            self._prepare()
        elif name == "startRecording":
            self._start_recording()
        elif name == "stopRecording":
            if self.rec is not None:
                self.rec.stop()
                self.rec = None
            self._refresh_pending()
        elif name == "upload":
            self._upload_call(arg, via_machine=True)
        elif name == "disableApp":
            self._disable(arg)

    def _disable(self, app_id: str) -> None:
        apps = [a for a in core.MEETING_APP_IDS if a in self.machine.enabled and a != app_id]
        try:
            self._write_key("MEETING_APPS", ",".join(apps), self.take.credentials.path)
        except (OSError, ValueError) as exc:
            self.take.log(f"call: could not switch {app_id} off ({exc.__class__.__name__})")

    def _prepare(self) -> None:
        """The consent state and the calendar event for the prompt that just opened (off the main loop)."""
        config = dataclasses.replace(self.take.config or core.Config())
        known_needed = self._consent_needed

        def work():
            known = self._consent(config) if known_needed else True
            self.scheduler.idle(self._prepared, known, self._calendar(config))

        self._spawn(work, "dictate-calls-prepare")

    def _prepared(self, known, event) -> None:
        if known is not True and not self._consent_needed:
            known = True                                   # the owner acknowledged while we asked: a stale answer
        self._consent_needed = known is not True          # unknown = show the notice: nothing records before an answer
        self._step("consentOK" if known else "consentNeeded")
        self._attach_event(event)

    def _attach_event(self, event) -> None:
        if self.machine.state not in OPEN_STATES:
            return                                         # the prompt went away while we asked
        self._step("event", event=event)
        self._store_event()

    def _store_event(self) -> None:
        if self.rec is not None and self.machine.state == "recording":
            try:
                core.update_call_meta(self.rec.folder, event=self.machine.event)
            except OSError as exc:
                self.take.log(f"call: could not save the event ({exc.__class__.__name__})")

    def _start_recording(self) -> None:
        machine = self.machine
        self._marks, self._levels = 0, (0.0, 0.0)
        app = machine.app
        serials = next((u["serials"] for u in self._last_users
                        if app is not None and core.meeting_app_for(u["binary"], u["name"]) == app), [])
        recording = self._recorder(machine.call_id, root=self.root, app=app, tap=self._tap if app else "all",
                                   mic=(self.take.config or core.Config()).mic_device, serials=serials, logger=self.take.log)
        try:
            recording.start()
        except (core.MissingTool, core.RecorderError, OSError, ValueError) as exc:
            # Nothing is recording: end the call as a failed one so the pill says why (× dismisses it).
            self.take.log(f"call: cannot start: {exc}")
            core.delete_call(self.root, machine.call_id)
            machine.step("stop", self._now())
            machine.step("failed", self._now(), reason=f"Couldn't record: {exc}")
            return
        self.rec = recording
        self._store_event()
        # A manual call with consent already known never opened the prompt, so nothing looked the event up.
        if machine.event is None:
            config = dataclasses.replace(self.take.config or core.Config())
            self._spawn(lambda: self.scheduler.idle(self._attach_event, self._calendar(config)), "dictate-calls-event")

    def _upload_call(self, call_id: str, via_machine: bool) -> None:
        if call_id in self._uploading:
            return
        self._uploading.add(call_id)
        config = dataclasses.replace(self.take.config or core.Config())

        def work():
            try:
                result = self._upload(config, self.root, call_id, self.take.log)
            except Exception as exc:                        # noqa: BLE001 — never stuck on "Uploading"
                result = core.CallUpload(False, reason=f"the upload failed ({exc.__class__.__name__})")
            self.scheduler.idle(self._uploaded, call_id, result, via_machine)

        self._spawn(work, "dictate-calls-upload")

    def _uploaded(self, call_id: str, result, via_machine: bool) -> None:
        self._uploading.discard(call_id)
        self.take.log(f"call: uploaded {call_id}" if result.ok else f"call: upload of {call_id} failed")
        if via_machine:
            self._step("uploaded", url=result.job_url) if result.ok else self._step("failed", reason=result.reason)
        elif not result.ok:
            self.take.say("Call upload failed", result.reason)
        self._refresh_pending()
        self.take.changed()

    def _refresh_pending(self) -> None:
        busy = self._uploading | ({self.machine.call_id} if self.machine.state in ("recording", "callEnded", "uploading") else set())
        self._pending = len([row for row in core.pending_calls(self.root) if row["id"] not in busy])

    # -- the card (prompt / notice) and the pill -----------------------------------------------------------------
    def card_action(self, action: str) -> None:
        state = self.machine.state
        if action in ("record", "notNow", "notThisCall", "never"):
            self._step("answer", answer=action)
        elif action == "settings":
            self.take._open_verb("calls")
        elif action == "understand" and state == "notice":
            self._understand()
        elif action in ("cancel", "dismiss"):
            self.dismiss()

    def card_key(self, key: str) -> bool:
        """Escape = Not now. Return = Record on the prompt only (never on the notice: a stray Return can't acknowledge
        consent), and not in the first 0.6 s after it appears."""
        if key == "Escape":
            self.dismiss()
        elif key == "Return" and self.machine.state == "prompt" and self._now() - self._card_at >= 0.6:
            self.card_action("record")
        else:
            return key == "Return"
        return True

    def _understand(self) -> None:
        """`I understand · Record`: the server stores it; if that fails it is logged and recording still starts (the
        owner did agree; the notice is shown again next time). shortcut: no error line on the notice."""
        config = dataclasses.replace(self.take.config or core.Config())

        def work():
            try:
                ok = self._ack(config)
            except Exception as exc:                        # noqa: BLE001
                self.take.log(f"call: the notice could not be saved ({exc.__class__.__name__})")
                ok = False
            self.scheduler.idle(self._acknowledged, ok)

        self._spawn(work, "dictate-calls-consent")

    def _acknowledged(self, ok: bool) -> None:
        if ok:
            self._consent_needed = False
        else:
            self.take.log("call: the notice was not saved on the app; recording anyway")   # shown again next time
        if self.machine.state == "notice":                  # the card may have been cancelled while the POST ran
            self._step("consentOK")

    def pill_action(self, label: str) -> None:
        if label == "Stop":
            self.stop()
        elif label == "Mark":
            self.mark()
        elif label == "Keep":
            self._step("keep")
        elif label == "Retry":
            self.retry()
        elif label == "Open":
            job_url = self.machine.job_url
            self.dismiss()
            if job_url:
                self.take._open_console(job_url)
        elif label == "Fix":
            self.take._open_verb("calls")

    # -- the actions (tray, pill) ---------------------------------------------------------------------------------
    def manual(self) -> None:
        self._step("manual")

    def stop(self) -> None:
        self._step("stop")

    def mark(self) -> None:
        if self.rec is None or self.machine.state != "recording":
            return
        try:
            marked = self.rec.add_mark()
        except OSError as exc:
            self.take.log(f"call: could not save the mark ({exc.__class__.__name__})")
            return
        if marked:
            self._marks += 1
            self.take.changed()

    def dismiss(self) -> None:
        if self.machine.state in ("prompt", "notice"):
            self._step("answer", answer="notNow")
        else:
            self._step("dismiss")

    def retry(self) -> None:
        """A failed call goes again (a call that never started has no folder: Retry just dismisses); with nothing
        failed, the oldest call kept on disk is uploaded."""
        if self.machine.state == "failed":
            folder = os.path.join(self.root, self.machine.call_id)
            self._step("retry" if os.path.exists(os.path.join(folder, "you.wav")) else "dismiss")
            return
        rows = [row for row in core.pending_calls(self.root) if row["id"] not in self._uploading]
        if rows and not self.recording():
            self._upload_call(rows[0]["id"], via_machine=False)

    def set_detect(self, on: bool) -> None:
        try:
            self._write_key("MEETING_DETECT", core.bool_value(on), self.take.credentials.path)
        except (OSError, ValueError) as exc:
            self.take.log(f"call: could not save the detection switch ({exc.__class__.__name__})")
            return
        self._detect = self.machine.detect = bool(on)
        self.take.changed()
