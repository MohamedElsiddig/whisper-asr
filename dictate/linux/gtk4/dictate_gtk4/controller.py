"""The take controller: the GTK 3 app's take wiring (start / stop / deliver / retry, the command socket, the evdev
listener, the KDE paste portal) without any widget, so it is tested with fakes and drives the GTK 4 windows, the tray
and — later — the layer-shell pill through one `on_change` callback.

Everything that records, uploads, cleans up, pastes and reports is `dictate_core` / `paste_portal` / `dictate_evdev`,
unchanged. What is new here is item 6: a certificate issue or a password that would cross plain http stops a take
BEFORE it records ("nothing recorded", 77-12), and the secret comes from the keyring through `conf.load_config`.

Main-loop discipline: public methods run on the main loop; worker threads hand their results back through
`scheduler.idle`. No method logs dictated text, a selection, a window title or an answer.
"""
from __future__ import annotations

import dataclasses
import json
import os
import threading
import time

import dictate_core as core

from . import conf, pill, server_state, server_url, tls

LIVE_STATES = ("listening", "transcribing", "limit-reached", "cleaning-up", "editing")
DONE_STATES = ("done-typed", "done-pasted", "done-copied", "paste-denied", "done-cleaned-copied", "done-edited",
               "done-edit-copied") + core.RAW_OUTCOMES
SHORTCUT_WATCH_MS = 2000
APP_WATCH_MS = 30000
TICK_MS = 100
LISTENER_RETRY_SEC = 30.0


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
        for listener in list(self.listeners):
            listener()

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

    def _finished(self, engine, result) -> None:
        if engine is not self.engine:
            return
        if result.outcome == "assistant":
            # shortcut: the assistant's question is not sent (no answer card without the layer-shell surface), upgrade
            # in part 2 once spike 1 passes — the GTK 3 app keeps the assistant on this machine until then.
            self._apply(core.Result("assistant-unavailable", core.EXIT_APP,
                                    message="the assistant answer card comes with the pill (P12 part 2)"))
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
        """No pill yet: nothing dwells, so the app is at rest at once (never stuck in a result state)."""
        if not self.pill.visible and self.state not in LIVE_STATES:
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
        self.state = "transcribing"
        self.changed()

        def work():
            try:
                result = engine.retry(self.mode, current)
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
        if self.state != "listening" or self.engine is None:
            self._ticker = None
            return False
        if self.engine.limit_hit():
            self._notify(f"Stopped at the {self.config.max_seconds}s limit")
            self.stop(limit=True)
            self._ticker = None
            return False
        if self._silence is not None:
            _levels, rms = core.wav_meter(self.engine.wav_path)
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

    def dispatch(self, verb: str) -> None:
        if verb in ("toggle", "dictate"):
            self.toggle("dictate")
        elif verb in ("translate", "edit", "assistant"):
            self.toggle(verb)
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
        self._stop_listener()
        if self.engine is not None and self.state == "listening":
            self.engine.cancel()
