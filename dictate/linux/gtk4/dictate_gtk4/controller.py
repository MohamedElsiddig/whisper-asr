"""The take controller: the GTK 3 app's take wiring (start / stop / deliver / retry, the command socket, the evdev
listener, the KDE paste portal) without any widget, so it is tested with fakes and drives the GTK 4 windows, the tray
and the layer-shell pill (`surface`).

Everything that records, uploads, cleans up, pastes and reports is `dictate_core` / `paste_portal` / `dictate_evdev`,
unchanged. P8.2 part 2 adds the layer-shell pill (`surface`, drawn from the GTK 3 `pill_model` words), the assistant
(question → answer card), the live preview and the GlobalShortcuts portal (press / release, one take per press). Part
1 added item 6: a certificate issue or a password that would cross plain http stops a take BEFORE it records
("nothing recorded", 77-12), and the secret comes from the keyring through `conf.load_config`.

Main-loop discipline: public methods run on the main loop; worker threads hand their results back through
`scheduler.idle`. No method logs dictated text, a selection, a window title or an answer.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import shutil
import subprocess
import threading
import time

import dictate_core as core

from . import calls, conf, gtk3_helpers as g3, pill, server_state, server_url, tls

LIVE_STATES = ("listening", "transcribing", "limit-reached", "cleaning-up", "editing")
DONE_STATES = ("done-typed", "done-pasted", "done-copied", "paste-denied", "done-cleaned-copied", "done-edited",
               "done-edit-copied") + core.RAW_OUTCOMES
SHORTCUT_WATCH_MS = 2000
APP_WATCH_MS = 30000
TICK_MS = 100
LISTENER_RETRY_SEC = 30.0
PRESS_DEDUPE_SEC = 0.6          # a portal press and a KDE command entry for the same chord: one take, not two
PORTAL_HOLD_MIN = 0.25          # dictate_evdev.LONE_HOLD_MIN: a shorter portal hold was a slip, it records nothing
PREVIEW_STATES = ("listening", "transcribing", "limit-reached")


class GLibScheduler:
    def __init__(self):
        from gi.repository import GLib
        self._glib = GLib

    def idle(self, fn, *args):
        self._glib.idle_add(lambda: fn(*args) and False)

    def timeout(self, ms: int, fn):
        return self._glib.timeout_add(ms, fn)

    def cancel(self, source):
        if source:
            self._glib.source_remove(source)


def listener_bindings(state) -> tuple[dict, list[str]]:
    """COPIED from `whisper-dictate` (GTK 3, `listener_bindings`): what the evdev listener owns for a shortcuts.json
    state — lone keys in both modes, chords only in Hold mode, never a chord KDE already runs."""
    chords = dict((state or {}).get("chords") or {})
    mode = str((state or {}).get("mode") or "toggle")
    bindings, problems = {}, []
    for name, text in core.action_chords(state).items():
        if name in core.ACTION_DEFAULTS:
            chords.setdefault(name, text)
    for name in ("dictate", "translate") + tuple(core.ACTION_DEFAULTS):
        text = chords.get(name)
        if not text:
            continue
        lone = core.single_key(text)
        if lone is not None and core.is_single_key(text):
            bindings[name] = (lone,)
            continue
        if mode != "hold":
            continue
        if name in core.ACTION_DEFAULTS and os.path.exists(core.extra_entry_path(name)):
            continue
        try:
            bindings[name] = core.parse_chord(str(text))
        except ValueError as exc:
            problems.append(f"the {name} shortcut {text!r} is not usable: {exc}")
    return bindings, problems


def result_line(result, *, paired: bool = False) -> tuple[str, str]:
    """(line1, line2) for a result — the notification text while there is no pill. Never the transcript. `paired`:
    the secret is a key or lives in the keyring, so "set PASSWORD in dictate.conf" would be wrong advice."""
    outcome = result.outcome
    if outcome == "wrong-password":
        return "Sign-in refused", "pair again in Settings" if paired else "check the password in Settings"
    if outcome in ("done-typed", "done-pasted"):
        return "Pasted", ""
    if outcome in ("done-copied", "paste-denied"):
        return "Copied", "press Ctrl+V to paste"
    if outcome in core.RAW_OUTCOMES:
        return "Pasted as spoken", core.cleanup_pill_line(result.fallback, result.fallback_reason)
    if outcome == "done-cleaned-copied":
        return "Cleaned text copied", "press Ctrl+V to use it"
    if outcome == "done-edited":
        return "Replaced", "Ctrl+Z undoes it"
    if outcome == "done-edit-copied":
        return "Edited text copied", "press Ctrl+V to use it"
    if outcome == "dictionary-echo":
        return "Didn't paste", "that sounded like your dictionary list"
    if outcome == "app-unreachable":
        return "Can't reach the app", "the take is kept — Retry from the tray"
    return "Failed", result.message or outcome.replace("-", " ")


class TakeController:
    def __init__(self, credentials: conf.Credentials, *, trust: tls.TrustStore | None = None, scheduler=None,
                 notify=None, clipboard=None, log=None, engine_factory=None, portal=None, evdev=None,
                 active_window=None, keeper=None, spawn=None):
        self.credentials = credentials
        self.trust = trust or tls.SHARED
        self.scheduler = scheduler or GLibScheduler()
        self._notify = notify or (lambda body, *_a, **_k: core.notify(body))
        self.clipboard = clipboard
        self.log = log or core.log
        self._engine_factory = engine_factory
        self.portal = portal                         # paste_portal.PortalPaste + worker, or None
        self.portal_worker = None
        self.evdev = evdev                           # the dictate_evdev module, or None
        self.active_window = active_window
        self.keeper = keeper
        self._spawn = spawn or (lambda fn, name: threading.Thread(target=fn, daemon=True, name=name).start())
        self.pill = pill.NotifyPill(self._notify)
        self.listeners = []                          # on_change callbacks (tray, windows)
        self.verb_handlers = []                      # (verb) -> None for settings / history / quit
        self.on_certificate = None                   # (issue) -> None: open the Trust / Review window
        self.on_first_run = None                     # () -> None: open the Welcome window
        self.config: core.Config | None = None
        self.config_error = ""
        self.state = "idle"
        self.mode = "dictate"
        self.engine = None
        self.last_text = ""
        self.message = ""
        self.server: dict | None = None
        self._probe_busy = False
        self._ticker = None
        self._silence = None
        self._hold = ""
        self.listener = None
        self._listener_wanted = None
        self._listener_retry_at = 0.0
        self._listener_record = None
        self.shortcut_state: dict = {}
        self.paste_state = "unknown"
        self._quitting = False
        # P8.2 part 2: the layer-shell pill (ui/pill_view.LayerShellPill) or None (notifications + tray only).
        self.surface = None
        self.shortcuts = None                        # shortcuts_portal.PortalShortcuts once bound, else None
        self._hide = None
        self._phase_started = 0.0
        self._preview = None
        self._levels = None
        self._last_result = None
        self._press = None                           # (source, action, monotonic) of the last take key
        self._portal_down = {}                       # action → monotonic press time (KDE's timestamp is 0)
        self._assistant = None                       # core.AssistantSession
        self._assistant_engine = None
        self._assistant_reply = None
        self._assistant_failure = None
        self._assistant_command = ""
        self.card = None                             # g3.answer_card(...) while the card shows
        self._card_shown_at = 0.0
        self._card_hide = None
        self._speaking = None
        self._speaker = None
        self._speech_path = ""
        self.calls = calls.CallController(self, scheduler=self.scheduler, spawn=self._spawn)   # P5 S10

    # -- config ------------------------------------------------------------------------------------------------
    def load_config(self) -> core.Config | None:
        try:
            self.config = conf.load_config(self.credentials, self.credentials.path)
            self.config_error = ""
            self._load_pin(self.config)
        except core.ConfigError as exc:
            self.config_error = str(exc)
            if self.config is None:
                self.config = core.Config()
        return self.config

    def _load_pin(self, config) -> None:
        origin = server_url.origin_of(config.app_url)
        if origin and origin.startswith("https://"):
            keys = conf.server_keys(self.credentials.path)
            self.trust.load(tls.Fingerprint.from_pin(keys["tls_pin"]), origin)

    def changed(self) -> None:
        self.calls.dictating(self.state in LIVE_STATES)      # no call prompt while a take runs
        for listener in list(self.listeners):
            listener()
        self.refresh_pill()

    # -- the pill (P8.2 part 2): the GTK 3 words, drawn by the layer-shell surface ---------------------------------
    def view(self):
        """The pill's words for the current state (`g3.pill_model`, the GTK 3 copy)."""
        config = self.config or core.Config()
        engine = self.engine
        result = self._last_result if self.state not in LIVE_STATES else None
        edit = {"key": core.shortcut_display(self.chords().get("edit") or "Meta+Alt+E"),
                "timeout": core.parse_edit_timeout(config.edit_timeout_sec)}
        if engine is not None and getattr(engine, "mode", "") == "edit":
            if getattr(engine, "selection", ""):
                edit["preview"] = core.selection_preview(engine.selection)
            edit["instruction"] = getattr(engine, "instruction", "")
        if result is not None and result.edit:
            edit.update(reason=result.fallback_reason, copy_reason=result.copy_reason,
                        rejected=bool(result.rejected), op=result.edit_op, code=result.code)
        return g3.pill_model(
            self.state, elapsed=engine.elapsed() if engine is not None else 0.0, mode=self.mode, model=config.model,
            language=config.language, text=self.last_text, duration=engine.elapsed() if engine is not None else 0.0,
            message=self.message, app_url=config.app_url,
            translate_target=getattr(engine, "target", None) or config.translate_target,
            cleaned=bool(result is not None and result.cleaned),
            fallback=result.fallback if result is not None else "",
            fallback_reason=result.fallback_reason if result is not None else "",
            text_model=result.cleanup_model if result is not None else "",
            phase_seconds=max(0.0, time.monotonic() - self._phase_started)
            if self.state in ("cleaning-up", "editing", "thinking") else 0.0,
            edit=edit, preview=self._preview,
            assistant={"reply": self._assistant_reply, "failure": self._assistant_failure,
                       "command": self._assistant_command, "can_retry": bool(self._assistant_command),
                       "speaking": self._speaking})

    def pill_words(self):
        """`view()` plus the GTK 4 wording the owner chose over the GTK 3 copy (11 Nov): a cleaned take that was pasted
        reads "Pasted · cleaned up", as in the approved image."""
        model = self.view()
        if self.state == "done-pasted" and model.line1 == "Done · cleaned up":
            model.line1 = "Pasted · cleaned up"
        return model

    def _call_view(self) -> dict | None:
        """The call's view while its pill/card is the one on screen: a lingering uploading/failed/done pill never
        covers a take, live or just finished (a prompt or a recording can't coexist with one anyway)."""
        view = self.calls.view()
        # an assistant answer card is shown while state == "idle", so it counts as the take's too
        live_take = (self.state != "idle" or self.card is not None) and view["state"] not in ("prompt", "notice", "recording", "callEnded")
        return None if view["state"] == "idle" or live_take else view

    def refresh_pill(self) -> None:
        if self.surface is None:
            return
        view = self._call_view()
        words, card = pill.call_words(view) if view else (None, None)
        if words is not None or card is not None:           # P5 S10: a call prompt, the recording pill and its results win
            self.surface.render(words or self.pill_words(), state=self.state, mode=self.mode, card=card,
                                levels=list(view["levels"]) if view["state"] == "recording" else None, speaking=False)
            return
        self.surface.render(self.pill_words(), state=self.state, mode=self.mode, card=self.card, levels=self._levels,
                            speaking=self._speaking is not None)

    def _arm_hide(self, seconds: float) -> None:
        self.scheduler.cancel(self._hide)
        self._hide = self.scheduler.timeout(int(seconds * 1000), self._hide_now)

    def _hide_now(self) -> bool:
        self._hide = None
        if self.state not in LIVE_STATES and self.state != "thinking":
            self.state = "idle"
            self.changed()
        return False

    # -- helpers the UI reads -------------------------------------------------------------------------------------
    def certificate_issue(self):
        return self.trust.blocking_issue(self.config.app_url) if self.config else None

    def can_retry(self) -> bool:
        return bool(self.engine is not None and self.engine.can_retry)

    def chords(self) -> dict:
        return core.action_chords(self.shortcut_state)

    def say(self, line1: str, line2: str = "", state: str = "") -> None:
        self.pill.show(pill.PillModel(state or self.state, line1, line2))

    # -- the take ----------------------------------------------------------------------------------------------
    def _new_engine(self, mode: str):
        if self._engine_factory is not None:
            return self._engine_factory(self.config, mode)
        keeper = self.keeper if self.config.restore_clipboard else None
        return core.TakeEngine(self.config, mode=mode, logger=self.log, notifier=self._notify,
                               clipboard=self.clipboard, keeper=keeper,
                               config_loader=conf.config_loader(self.credentials))

    def refusal(self) -> tuple[str, str] | None:
        """Why a take may not start (nothing is recorded then): (state, sentence) or None."""
        config = self.config
        if self.config_error:
            return "config-error", self.config_error
        if config is None or not config.exists:
            return "first-run", "Set up Whisper Dictate first"
        issue = self.trust.blocking_issue(config.app_url)
        if issue is not None:
            word = "Certificate changed" if issue.kind == "changed" else "Certificate not trusted yet"
            return "certificate", f"{word} · nothing recorded · review it"
        if self.credentials.blocked:                 # set by the one gate in conf.load_config
            return "password-blocked", "Password not sent · nothing recorded · not encrypted"
        return None

    def start(self, mode: str = "dictate") -> bool:
        if self.state in LIVE_STATES:
            return False
        if self.calls.recording():                   # P5 S10: one microphone, one recording at a time
            self.say("Recording a call", "stop it first to dictate")
            return False
        self._end_assistant("dismissed")             # a new key press replaces the card or the question
        self.scheduler.cancel(self._hide)
        self._hide = None
        self.load_config()
        refused = self.refusal()
        if refused is not None:
            state, sentence = refused
            self.log(f"take refused before recording ({state})")
            if state == "first-run" and self.on_first_run is not None:
                self.on_first_run()
            elif state == "certificate" and self.on_certificate is not None:
                self.on_certificate(self.certificate_issue())
            self.state = state
            self.message = sentence
            self.say(sentence, state=state if state != "certificate" else "certificate")
            self.changed()
            self._settle()
            return False
        engine = self._new_engine(mode)
        self.engine = engine
        failure = engine.start()
        if failure is not None:
            if failure.outcome != "busy":
                self._apply(failure)
            return False
        self.mode = mode
        self.state = "listening"
        self.message = ""
        self._preview = None
        self._levels = None
        self._last_result = None
        if self.surface is not None and hasattr(engine, "start_preview") and engine.start_preview(
                on_update=lambda snapshot: self.scheduler.idle(self._preview_update, engine, snapshot)):
            self.log("preview: started")
        self._lookup_app(engine)
        if mode == "edit":
            engine.edit_verifier = self._edit_verifier
            self._read_selection(engine)
        self._silence = (core.SilenceTracker(threshold=self.config.silence_rms, seconds=self.config.silence_sec)
                         if self.config.auto_stop_silence and self.config.silence_sec > 0 else None)
        self._start_ticker()
        self.log(f"take started (mode {mode})")
        self.changed()
        return True

    def toggle(self, mode: str = "dictate") -> None:
        if self.state == "listening":
            self.stop()
        elif self.state in LIVE_STATES:
            self.log("a take is still being transcribed; ignoring the press")
        else:
            self.start(mode)

    def stop(self, limit: bool = False) -> None:
        if self.state != "listening" or self.engine is None:
            return
        self.state = "limit-reached" if limit else "transcribing"
        self._silence = None
        self._hold = ""
        engine = self.engine
        self.changed()

        def work():
            try:
                result = engine.finish(limit=limit)
            except Exception as exc:                    # noqa: BLE001 — never stuck on Transcribing…
                self.log(f"finish failed: {exc.__class__.__name__}")
                result = core.Result("http-error", core.EXIT_APP, message="the take failed")
            self.scheduler.idle(self._finished, engine, result)

        self._spawn(work, "dictate-post")

    def cancel(self) -> None:
        if self.state != "listening" or self.engine is None:
            return
        self.engine.cancel()
        self.engine = None
        self.state = "idle"
        self._hold = ""
        self._silence = None
        self.changed()

    def _preview_update(self, engine, snapshot) -> None:
        if engine is self.engine and self.state in PREVIEW_STATES:
            self._preview = snapshot
            self.refresh_pill()

    def _finished(self, engine, result) -> None:
        if engine is not self.engine:
            return
        self._preview = None                         # the final text is in: the preview words go
        if result.outcome == "assistant":
            if self.surface is None:
                # shortcut: no question is sent without the layer-shell pill (the answer card lives on it); a
                # notification-only answer would leave the answer in Plasma's notification history.
                self._apply(core.Result("assistant-unavailable", core.EXIT_APP,
                                        message="Ask Assistant needs the pill (install gtk4-layer-shell)"))
                return
            self._start_assistant(engine, result.text)
            return
        if result.outcome != "text":
            self._apply(result)
            return
        if result.edit and result.copy_reason:
            if self.keeper is not None:
                self.keeper.cancel()
            copied = bool(core.set_clipboard(result.text, self.clipboard, self.log))
            self._apply(engine.complete_edit_copy(result, copied))
            return
        if self._portal_ready():
            source = core.set_clipboard(result.text, self.clipboard, self.log)
            if source and self._portal_paste(engine, result, source):
                return
        self._deliver(engine, result)

    def _deliver(self, engine, result) -> None:
        """On the main loop, as in the GTK 3 app: the clipboard callable and the keeper are main-thread objects."""
        try:
            done = engine.deliver(result)
        except Exception as exc:                        # noqa: BLE001
            self.log(f"delivery failed: {exc.__class__.__name__}")
            done = core.Result("type-failed", core.EXIT_APP, message="the text could not be pasted")
        self._apply(done)

    def _apply(self, result) -> None:
        self._last_result = result
        self.state = result.outcome
        self.message = result.message
        if result.outcome in DONE_STATES:
            self.last_text = result.text or self.last_text
        elif result.outcome in ("translate-failed", "dictionary-echo") and result.transcript:
            self.last_text = result.transcript
        paired = self.credentials.where() == conf.AUTH_KEYRING or \
            server_url.credential_kind(getattr(self.config, "password", "")) == "key"
        line1, line2 = result_line(result, paired=paired)
        self.say(line1, line2, state=result.outcome)
        self.changed()
        self._settle()

    def _settle(self) -> None:
        """With the pill a result dwells for its drain time (errors 8 s); without it the app is at rest at once."""
        if self.state in LIVE_STATES:
            return
        if self.surface is not None:
            self._arm_hide(self.view().drain or g3.DONE_HIDE)
            return
        self.state = "idle"
        self.changed()

    # -- retry / copy ------------------------------------------------------------------------------------------
    def retry(self) -> bool:
        if self.state in LIVE_STATES or self.engine is None:
            return False
        self.load_config()
        refused = self.refusal()
        if refused is not None and refused[0] in ("certificate", "password-blocked"):
            self.say(refused[1], state=refused[0])
            if refused[0] == "certificate" and self.on_certificate is not None:
                self.on_certificate(self.certificate_issue())
            return False
        engine, current = self.engine, (None if self.config_error else self.config)
        edit = self.state in ("edit-timeout", "edit-failed")
        self.state = "editing" if edit else "transcribing"
        self._phase_started = time.monotonic()
        self.changed()

        def work():
            try:
                result = engine.retry_edit(current) if edit else engine.retry(self.mode, current)
                if result is None and edit:
                    result = core.Result("edit-failed", core.EXIT_APP, message="the retry failed", edit=True)
            except Exception as exc:                    # noqa: BLE001
                self.log(f"retry failed: {exc.__class__.__name__}")
                result = core.Result("http-error", core.EXIT_APP, message="the retry failed")
            self.scheduler.idle(self._retried, engine, result)

        self._spawn(work, "dictate-retry")
        return True

    def _retried(self, engine, result) -> None:
        if engine is not self.engine:
            return
        if result is None:
            self.state = "idle"
            self.start(self.mode)
            return
        self.state = "transcribing"
        self._finished(engine, result)

    def adopt_failed_take(self) -> bool:
        if self.engine is not None or not getattr(self.config, "exists", False):
            return False
        kept = core.load_failed_take()
        if kept is None:
            return False
        engine = self._new_engine(kept["mode"])
        if not engine.adopt_failed_take(kept):
            return False
        self.engine = engine
        self.mode = kept["mode"]
        self.changed()
        return True

    def copy_last(self) -> bool:
        if not self.last_text:
            return False
        if self.keeper is not None:
            self.keeper.cancel()
        ok = bool(core.set_clipboard(self.last_text, self.clipboard, self.log))
        self._notify("Copied — press Ctrl+V to paste" if ok else "Couldn't copy — no clipboard tool")
        return ok

    # -- per-take side lookups ---------------------------------------------------------------------------------
    def _lookup_app(self, engine) -> None:
        finder = self.active_window
        if finder is None or finder.backend == "none":
            engine.set_app(None)
            return

        def work():
            app = None
            try:
                found = finder.lookup()
                if found:
                    app = core.window_app(found.get("class", ""), found.get("desktop", ""), found.get("title", ""))
            except Exception as exc:                    # noqa: BLE001
                self.log(f"app lookup failed ({exc.__class__.__name__})")
            engine.set_app(app)

        self._spawn(work, "dictate-app-lookup")

    def _read_selection(self, engine) -> None:
        def work():
            try:
                read = core.read_primary_selection()
            except Exception as exc:                    # noqa: BLE001
                read = core.SelectionRead("unavailable", why=exc.__class__.__name__)
            engine.set_selection(read)
            self.log(f"edit: selection {read.kind}")
            self.scheduler.idle(self._selection_read, engine)

        self._spawn(work, "dictate-selection")

    def _selection_read(self, engine) -> None:
        if engine is not self.engine or engine.selection_state == "found":
            return
        result = engine.abort_edit()
        if result is not None:
            self._hold = ""
            self._silence = None
            self._apply(result)

    def _edit_verifier(self, selection: str, app) -> str:
        # shortcut: no same-window check (the GTK 3 app also compares the focused app), upgrade with the pill in part 2.
        if app is not None and core.is_copy_only_app(app.id):
            return "terminal"
        now = core.read_primary_selection()
        return "" if now.kind == "found" and now.text == selection else "moved"

    # -- the 100 ms watch while recording ----------------------------------------------------------------------
    def _start_ticker(self) -> None:
        if self._ticker is None:
            self._ticker = self.scheduler.timeout(TICK_MS, self._tick)

    def _tick(self) -> bool:
        if self.state in LIVE_STATES and self.state != "listening" and self.engine is not None \
                and self.surface is not None:
            phase = getattr(self.engine, "state", "")
            if phase in ("cleaning-up", "editing") and phase != self.state:
                self.state = phase                       # the engine moved on: Cleaning up… / Editing…
                self._phase_started = time.monotonic()
                self.changed()
            else:
                self.refresh_pill()                      # the phase clock
            return True
        if self.state != "listening" or self.engine is None:
            self._ticker = None
            return False
        if self.engine.limit_hit():
            self._notify(f"Stopped at the {self.config.max_seconds}s limit")
            self.stop(limit=True)
            self._ticker = None
            return False
        levels, rms = core.wav_meter(self.engine.wav_path) if (self.surface or self._silence) else ([], 0.0)
        if self.surface is not None:
            self._levels = levels
            self.refresh_pill()
        if self._silence is not None:
            if self._silence.update(time.monotonic(), rms):
                self.log(f"auto-stop after {self.config.silence_sec:g}s of silence; transcribing")
                self.stop()
                self._ticker = None
                return False
        return True

    # -- the command socket (`whisper-dictate --toggle` from KDE, dictate.sh) ------------------------------------
    def socket_handler(self, verb: str) -> str:
        if verb == "status":
            elapsed = int(self.engine.elapsed()) if self.engine and self.state == "listening" else 0
            return json.dumps({"state": self.state, "mode": self.mode, "recording": self.state == "listening",
                               "elapsed": elapsed, "can_retry": self.can_retry(), "app": "gtk4"})
        self.scheduler.idle(self.dispatch, verb)
        return "ok"

    def first_of_press(self, source: str, action: str) -> bool:
        """One take per press: the portal chord and an old KDE command entry on the same keys both arrive within
        PRESS_DEDUPE_SEC; the second (from the other source) is dropped."""
        now = time.monotonic()
        last, self._press = self._press, (source, action, now)
        return not (last and last[0] != source and last[1] == action and now - last[2] < PRESS_DEDUPE_SEC)

    def dispatch(self, verb: str) -> None:
        if verb in ("toggle", "dictate", "translate", "edit", "assistant"):
            action = "dictate" if verb == "toggle" else verb
            if self.first_of_press("socket", action):
                self.toggle(action)
        elif verb == "cancel":
            self.cancel()
        elif verb in ("settings", "quit", "history"):
            for listener in list(self.verb_handlers):
                listener(verb)

    # -- the evdev listener (Hold mode + single keys) ------------------------------------------------------------
    def watch_shortcuts(self) -> bool:
        state = core.read_shortcuts_state()
        self.shortcut_state = state
        wanted = (state.get("mode"), json.dumps(state.get("chords") or {}, sort_keys=True))
        if wanted != self._listener_wanted:
            if self.apply_shortcuts(state):
                self._listener_wanted = wanted
        elif self.listener is None and self._listener_retry_at and time.monotonic() >= self._listener_retry_at:
            self.apply_shortcuts(state)
        return True

    def apply_shortcuts(self, state) -> bool:
        if self._hold == "listener" and self.state == "listening":
            return False
        self._stop_listener()
        self._listener_retry_at = 0.0
        bindings, problems = listener_bindings(state)
        if self.shortcuts is not None:               # the portal owns every chord: evdev keeps the single keys only
            bindings = {name: keys for name, keys in bindings.items()
                        if len(keys) == 1 and core.is_single_key(keys[0])}
            problems = []
        if problems:
            self._write_listener_state("failed", 0, problems[0])
            return True
        if not bindings:
            self._write_listener_state("off", 0, "toggle mode — the key combinations are KDE's")
            return True
        if self.evdev is None:
            self._write_listener_state("failed", 0, "dictate_evdev.py is not installed")
            return True
        listener = self.evdev.EvdevListener(bindings, sink=lambda events: self.scheduler.idle(self._events, events),
                                            logger=self.log, mode=str(state.get("mode") or "toggle"),
                                            take_limit=self.config.max_seconds if self.config else 0)
        try:
            count = listener.start()
        except (self.evdev.EvdevError, OSError) as exc:
            self._listener_retry_at = time.monotonic() + LISTENER_RETRY_SEC
            kind = getattr(exc, "kind", "")
            self._write_listener_state("no-permission" if kind == "no-permission" else "failed", 0, str(exc))
            return True
        self.listener = listener
        self._write_listener_state("ready", count, "")
        return True

    def _stop_listener(self) -> None:
        listener, self.listener = self.listener, None
        if listener is not None:
            try:
                listener.stop()
            except Exception as exc:                    # noqa: BLE001
                self.log(f"hold: the listener did not stop cleanly ({exc.__class__.__name__})")

    def _write_listener_state(self, state: str, devices: int, reason: str) -> None:
        record = (state, int(devices), reason)
        if record == self._listener_record:
            return
        self._listener_record = record
        try:
            core.write_listener_state({"state": state, "devices": int(devices), "reason": reason,
                                       "pid": os.getpid(), "at": time.time()})
        except (OSError, ValueError) as exc:
            self.log(f"hold: cannot write the listener state ({exc.__class__.__name__})")

    def _events(self, events) -> None:
        if self._quitting:
            return
        for event in events:
            if event.kind == "press":
                self._pressed(event)
            elif event.kind == "release":
                self._released(event)

    def _pressed(self, event) -> None:
        if getattr(event, "reason", "") == "tap" and self._hold == "listener" and self.state == "listening" \
                and event.name == self.mode:
            self._hold = ""
            self.stop()
            return
        if self.state in LIVE_STATES:
            return
        self._hold = "listener"
        self.start(event.name if event.name in core.TAKE_MODES else "dictate")
        if self.state != "listening":
            self._hold = ""

    def _released(self, event) -> None:
        if self._hold != "listener":
            return
        self._hold = ""
        if self.state != "listening":
            return
        if getattr(event, "reason", "") == "combo":
            self.cancel()
            self._notify("Take dropped — another key was pressed")
        else:
            self.stop()

    # -- GlobalShortcuts portal (P8.2 part 2): Activated / Deactivated → press / release -------------------------
    def portal_pressed(self, action: str) -> None:
        """Hold mode: start, the release stops. Press mode: toggle. One take per press (`first_of_press`)."""
        if not self.first_of_press("portal", action) or self._quitting:
            return
        if str(self.shortcut_state.get("mode") or "toggle") != "hold":
            self.toggle(action)
            return
        if self.state in LIVE_STATES:
            return
        self._hold = "portal"
        self.start(action if action in core.TAKE_MODES else "dictate")
        self._portal_down[action] = time.monotonic()   # after start(): the recorder's ~0.3 s start is not "held"
        if self.state != "listening":
            self._hold = ""

    def portal_lost(self) -> None:
        """The portal session closed or the portal left the bus: no Deactivated will come, so a portal hold stops now
        (it would otherwise record to the length limit)."""
        if self._hold == "portal" and self.state == "listening":
            self._hold = ""
            self.log("hold: the shortcuts portal went away during a hold; transcribing")
            self.stop()

    def portal_released(self, action: str) -> None:
        held = time.monotonic() - self._portal_down.pop(action, time.monotonic())
        if self._hold != "portal" or self.state != "listening" or action != self.mode:
            return
        self._hold = ""
        if held < PORTAL_HOLD_MIN:
            self.log(f"hold: released after {held:.2f} s — too short, nothing recorded")
            self.cancel()
        else:
            self.stop()

    # -- the pill's buttons --------------------------------------------------------------------------------------
    def pill_action(self, action: str) -> None:
        if self._call_view():                        # P5 S10: the call's pill is the one on screen
            self.calls.pill_action(action)
            return
        state = self.state
        if action == "Stop":
            self.stop()
        elif action == "Copy":
            self.copy_last()
        elif action in ("Original", "Result"):
            self.copy_edit_part(action)
        elif action == "Retry" and state == "assistant-notice":
            self.retry_assistant()
        elif action == "Retry":
            self.retry()
        elif action == "Open" and state == "assistant-notice":
            self._assistant_open_notice()
        elif action == "Open":
            self._open_verb("settings")
        elif action == "Set Up":
            self._open_console(g3.WORDING_PATH)

    def pill_cancel(self) -> None:
        """× : the take is thrown away; while an edit runs it stops waiting; while thinking the question ends."""
        view = self._call_view()
        if view and view["state"] in ("done", "failed"):
            self.calls.dismiss()
            return
        if self.state == "editing" and self.engine is not None:
            self.engine.cancel_edit()
        elif self.state == "thinking":
            self.cancel_assistant()
        else:
            self.cancel()

    def _open_verb(self, verb: str) -> None:
        for listener in list(self.verb_handlers):
            listener(verb)

    def _open_console(self, path: str) -> bool:
        """Only a console path under APP_URL (`core.assistant_open_url`); anything else is refused."""
        url = core.assistant_open_url(self.config.app_url, path) if self.config else None
        if url is None:
            self.log("assistant: refused to open a path that is not a console page")
            return False
        try:
            from gi.repository import Gio
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception as exc:                        # noqa: BLE001 — no browser handler
            self.log(f"could not open the page ({exc.__class__.__name__})")
            return False
        return True

    def copy_edit_part(self, which: str) -> bool:
        """`Original` / `Result`: COPY (never paste) the selection as it was, or the rewrite (the refused one)."""
        result = self._last_result
        if result is None or not result.edit:
            return False
        text = {"Original": result.transcript, "Result": result.rejected or result.text}.get(which) or ""
        if not text:
            return False
        if self.keeper is not None:
            self.keeper.cancel()
        ok = bool(core.set_clipboard(text, self.clipboard, self.log))
        self._notify(f"{which} copied — press Ctrl+V to paste" if ok else "Couldn't copy — no clipboard tool")
        return ok

    # -- the assistant (#75-4 A on the pill + answer card) -------------------------------------------------------
    def _start_assistant(self, engine, command: str) -> None:
        """Ask: `POST /v1/assistant` on a worker thread (core.AssistantSession polls a running task)."""
        self._end_assistant(None)
        self._assistant_engine, self._assistant_command = engine, command
        self._assistant_reply = self._assistant_failure = None
        if not command:
            self._assistant_notice(failure={"code": "text_required", "detail": ""})
            return
        session = core.AssistantSession(
            self.config, engine.answered_id or engine.dictation_id, engine.app,
            on_update=lambda update: self.scheduler.idle(self._assistant_update, session, update), logger=self.log)
        self._assistant = session
        self.state = "thinking"
        self._phase_started = time.monotonic()
        self.changed()
        session.ask(command)

    def _assistant_update(self, session, update) -> None:
        if session is not self._assistant:
            return                                       # a newer question, a dismissed card
        if update["kind"] == "failed":
            if update.get("code") == "client_timeout" and self._assistant_engine is not None:
                self._assistant_engine.report_assistant("client-timeout", answered=False)
            self._assistant_notice(failure=update)
            return
        reply = self._assistant_reply = update["reply"]
        if reply.status == "running":
            self.state = "thinking"
            self.changed()
        elif reply.status in ("done", "confirm", "choose"):
            self._show_card(reply)
            if reply.status == "done" and reply.speak and self._can_speak(reply):
                self.speak_answer()
        else:
            self._assistant_notice(reply=reply)

    def _assistant_notice(self, *, reply=None, failure=None) -> None:
        self._hide_card()
        self._assistant_reply, self._assistant_failure = reply, failure
        self.state = "assistant-notice"
        self.changed()
        self._arm_hide(self.view().drain or g3.ASSISTANT_NOTICE)

    def cancel_assistant(self) -> bool:
        session, self._assistant = self._assistant, None
        if session is None:
            return False
        session.cancel()
        self.log("assistant: cancelled by ×")
        self._assistant_notice(reply=core.AssistantReply(id="", status="cancelled"))
        return True

    def retry_assistant(self) -> bool:
        if self._assistant_engine is None or not self._assistant_command:
            return False
        self._start_assistant(self._assistant_engine, self._assistant_command)
        return True

    def _assistant_open_notice(self) -> None:
        reply, failure = self._assistant_reply, self._assistant_failure
        code = (failure or {}).get("code")
        if code == "assistant_off":
            self._open_console(core.ASSISTANT_SETTINGS_PAGE)
        elif code == "unauthorized":
            self._open_verb("settings")
        elif reply is not None and reply.open_action:
            self._open_console(reply.open_action["path"])

    def _end_assistant(self, outcome) -> None:
        """Drop the question (no late update reaches the pill); `outcome` is reported for a shown answer."""
        session, self._assistant = self._assistant, None
        if session is not None:
            last = session.last
            if last is None or (last.get("kind") == "reply" and last["reply"].status == "running"):
                session.cancel()
            session.close()
        if self.card is not None and outcome and self._assistant_engine is not None:
            self._assistant_engine.report_assistant(outcome)
        self.stop_speaking()
        self._hide_card()

    def _show_card(self, reply) -> None:
        card = g3.answer_card(reply, can_speak=self._can_speak(reply))
        if card is None:
            return
        self._assistant_reply = reply
        self.card = card
        self._card_shown_at = time.monotonic()
        self.state = "idle"                              # the pill's job is done: the card shows the answer
        self.scheduler.cancel(self._card_hide)
        self._card_hide = self.scheduler.timeout(int(max(1.0, card.get("dwell") or g3.ASSISTANT_DWELL) * 1000),
                                                 self._card_timed_out)
        self.changed()

    def _card_timed_out(self) -> bool:
        self._card_hide = None
        if self.card is not None and self._assistant_engine is not None:
            self._assistant_engine.report_assistant("dismissed", answered=self.card["kind"] == "answer")
        self._hide_card()
        return False

    def _hide_card(self) -> None:
        self.scheduler.cancel(self._card_hide)
        self._card_hide = None
        if self.card is not None:
            self.card = None
            self.changed()

    def card_action(self, action: str, arg=None) -> None:
        """A card button, a source link (`arg` = its path), a choice (`arg` = its token), Escape (`dismiss`)."""
        if self.calls.view()["state"] in ("prompt", "notice"):       # P5 S10: the call prompt / notice card
            self.calls.card_action(action)
            return
        reply, engine, card = self._assistant_reply, self._assistant_engine, self.card
        if card is None or reply is None:
            return
        if action == "copy" and reply.copy_text:
            if self.keeper is not None:
                self.keeper.cancel()
            ok = bool(core.set_clipboard(reply.copy_text, self.clipboard, self.log))
            self._notify("Answer copied — press Ctrl+V to paste" if ok else "Couldn't copy — no clipboard tool")
            if engine is not None and ok:
                engine.report_assistant("copied")
        elif action == "open" and reply.open_action:
            if self._open_console(reply.open_action["path"]) and engine is not None:
                engine.report_assistant("opened")
        elif action == "link" and arg:
            self._open_console(arg)
        elif action == "speak" and self._speaking is not None:
            self.stop_speaking()
        elif action == "speak":
            self.speak_answer()
        elif action == "go" and card["kind"] == "confirm" and card.get("token"):
            self._answer_card(card["token"], True, "confirmed")
        elif action == "choice" and arg:
            self._answer_card(arg, True, "confirmed")
        elif action in ("cancel", "dismiss"):
            if card["kind"] in ("confirm", "choose"):
                token = card.get("token") or (reply.choices[0]["token"] if reply.choices else None)
                if token:
                    self._answer_card(token, False, "declined")
                    return
            if engine is not None:
                engine.report_assistant("dismissed")
            self.stop_speaking()
            self._assistant = None
            self._hide_card()

    def _answer_card(self, token: str, accept: bool, outcome: str) -> None:
        session, engine = self._assistant, self._assistant_engine
        if engine is not None:
            engine.report_assistant(outcome, answered=False)
        self._hide_card()
        if session is None:
            return
        if not accept:
            self._assistant_reply = None                 # the app ends the task; its `cancelled` answer is shown
        self.state = "thinking"
        self._phase_started = time.monotonic()
        self.changed()
        session.answer(token, accept)

    def card_key(self, key: str, control: bool = False) -> bool:
        """`Escape` · `Return` (Ctrl+Return; nothing in the first 0.6 s) · `1`–`3` on a choose card."""
        if self.calls.view()["state"] in ("prompt", "notice"):
            return self.calls.card_key(key)
        card = self.card
        if card is None:
            return False
        if key == "Escape":
            if self._speaking is not None:
                self.stop_speaking()
            else:
                self.card_action("dismiss")
            return True
        if key == "Return":
            action = g3.card_return_action(card, time.monotonic() - self._card_shown_at, control)
            if action:
                self.card_action(action)
            return True
        if card["kind"] == "choose" and key in ("1", "2", "3"):
            for index, _title, _meta, token in card["choices"]:
                if index == int(key):
                    self.card_action("choice", token)
                    return True
        return False

    # Read aloud: `/v1/audio/speech` → a 0600 WAV in the runtime dir → pw-play / paplay
    @staticmethod
    def _player() -> str | None:
        return shutil.which("pw-play") or shutil.which("paplay")

    def _can_speak(self, reply) -> bool:
        speech = (reply.speech or {}) if reply is not None else {}
        return bool(speech.get("available") and speech.get("model") and self._player())

    def speak_answer(self) -> bool:
        reply, engine = self._assistant_reply, self._assistant_engine
        if reply is None or not reply.answer or not self._can_speak(reply):
            return False
        speech, config, player = reply.speech, self.config, self._player()
        self._speaking = {"voice": speech.get("voice") or speech.get("model")}
        self.refresh_pill()

        def work():
            audio = core.fetch_speech(config, reply.answer, speech["model"], speech.get("voice"))
            self.scheduler.idle(self._speech_ready, audio, player, engine)

        self._spawn(work, "dictate-speech")
        return True

    def _speech_ready(self, audio, player, engine) -> None:
        if self._speaking is None:
            return                                       # stopped while it was being made
        if not audio:
            self._speaking = None
            self._notify("Couldn't read the answer aloud")
            self.refresh_pill()
            return
        self._drop_speech_file()
        try:
            self._speech_path = core.write_private_file(core.app_runtime_dir(), "answer-", ".wav", audio)
            self._speaker = subprocess.Popen([player, self._speech_path], stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.log(f"assistant: could not play the answer ({exc.__class__.__name__})")
            self.stop_speaking()
            return
        if engine is not None:
            engine.report_assistant("spoken")
        self.scheduler.timeout(250, self._watch_speaker)

    def _watch_speaker(self) -> bool:
        if self._speaker is not None and self._speaker.poll() is None:
            return True
        self._speaker = None
        if self._speaking is not None:
            self._speaking = None
            self.refresh_pill()
        self._drop_speech_file()
        return False

    def _drop_speech_file(self) -> None:
        path, self._speech_path = self._speech_path, ""
        if path:
            with contextlib.suppress(OSError):
                os.unlink(path)

    def stop_speaking(self) -> None:
        speaker, self._speaker = self._speaker, None
        was = self._speaking is not None
        self._speaking = None
        if speaker is not None and speaker.poll() is None:
            speaker.terminate()
        self._drop_speech_file()
        if was:
            self.refresh_pill()

    # -- KDE paste portal --------------------------------------------------------------------------------------
    def _portal_ready(self) -> bool:
        paste = self.portal
        return bool(paste is not None and self.portal_worker is not None and paste.status == "ready"
                    and self.config is not None and str(self.config.paste_portal).lower() == "auto")

    def _portal_paste(self, engine, result, source: str) -> bool:
        paste, worker = self.portal, self.portal_worker
        pattern = core.normalise_paste_chord(self.config.paste_chord)
        settle = paste.settle_delay()

        def job():
            return core.portal_deliver(result.text, paste.chord, copied=source, pattern=pattern, settle=settle,
                                       logger=self.log, keeper=engine.keeper)

        return bool(worker.submit("paste", job, lambda via: self._portal_done(engine, result, via)))

    def _portal_done(self, engine, result, via) -> bool:
        if engine is self.engine:
            self._apply(engine.complete_delivery(result, via or "copied"))
        return False

    def open_portal(self, reason: str = "app start") -> bool:
        """Ask KDE for the keyboard-only paste grant on the worker thread, at rest only (D6)."""
        if self.portal is None or self.portal_worker is None or self.state in LIVE_STATES:
            return False
        if self.config is None or str(self.config.paste_portal).lower() != "auto":
            self.paste_state = "off"
            return False
        self.paste_state = "waiting"
        self.log(f"portal: opening the paste session ({reason})")

        def done(status):
            self.paste_state = status or "unavailable"
            self.changed()
            return False

        return bool(self.portal_worker.submit("open", self.portal.open, done))

    # -- the server probe --------------------------------------------------------------------------------------
    def probe(self, then=None) -> None:
        if self._probe_busy or self.config is None or not self.config.exists or self.config_error:
            return
        self._probe_busy = True
        config = dataclasses.replace(self.config)

        def work():
            try:
                state = server_state.fetch(config)
            except Exception as exc:                    # noqa: BLE001
                state = {"state": "unreachable", "line": f"the check failed ({exc.__class__.__name__})"}
            self.scheduler.idle(self._probed, state, then)

        self._spawn(work, "dictate-probe")

    def _probed(self, state, then) -> None:
        self._probe_busy = False
        self.server = state
        if state.get("state") == "certificate" and self.on_certificate is not None and state.get("issue") is not None:
            self.on_certificate(state["issue"])
        self.changed()
        if then is not None:
            then(state)

    def watch_app(self) -> bool:
        self.probe()
        return True

    def shutdown(self) -> None:
        self._quitting = True
        self.calls.shutdown()
        self._stop_listener()
        self._end_assistant(None)
        if self.shortcuts is not None:
            self.shortcuts.close()
        if self.engine is not None and self.state == "listening":
            self.engine.cancel()
