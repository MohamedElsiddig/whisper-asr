"""[sample] data for the render probe and the CURRENT vs NEW captures — the same values the approved mockup draws
(host gpu-laptop.local, model large-v3-turbo, 42 ms, the four history rows). Placeholders only: no real host, key or
dictation. Builds a real MainWindow / WelcomeWindow over a fake server, never the network."""
import os

import dictate_core as core

from dictate_gtk4 import conf, controller, tls
from dictate_gtk4.keyring_store import SecretStore


class MemorySecret:
    """An in-memory stand-in for gi.repository.Secret (the captures show the keyring wording, no real keyring)."""

    class SchemaFlags:
        NONE = 0

    class SchemaAttributeType:
        STRING = 0

    COLLECTION_DEFAULT = "default"

    class Schema:
        @staticmethod
        def new(name, flags, attrs):
            return name

    def __init__(self):
        self.items = {}

    def password_store_sync(self, schema, attrs, collection, label, secret, cancellable):
        self.items[attrs["origin"]] = secret
        return True

    def password_lookup_sync(self, schema, attrs, cancellable):
        return self.items.get(attrs["origin"])

    def password_clear_sync(self, schema, attrs, cancellable):
        return self.items.pop(attrs["origin"], None) is not None

HOST_URL = "https://gpu-laptop.local:8443"
CHORDS = {"dictate": "Meta+Ctrl+D", "translate": "Meta+Alt+T", "edit": "Meta+Ctrl+E"}
FINGERPRINT = tls.Fingerprint(bytes.fromhex("3F2A9C1107BE44D08E61C2F35A901D7B") + b"\x00" * 16)

SERVER = {"state": "connected", "line": "Connected · 42 ms", "ms": 42, "model": "large-v3-turbo",
          "worker_online": True, "can_change_settings": True, "via": "password", "key": None, "history": True,
          "assistant": True, "preview": True, "gpu_policy": "smart",
          "text_model": {"state": "ready", "model": "sample-7b-instruct", "source": "LM Studio"}}
SERVER_KEY = dict(SERVER, via="key", can_change_settings=False,
                  key={"id": "k1", "name": "Work laptop", "prefix": "wak_k3x9"})

ITEMS = [
    {"id": "take-0001", "created_at": "2026-11-11T13:21:00Z", "client": "linux", "mode": "dictate", "target": None,
     "app": {"name": "Kate"}, "status": "ok", "audio_available": True, "audio_sec": 4.1, "model": "large-v3-turbo",
     "text": {"spoken": "um so the meeting moved to uh wednesday at ten", "translated": None,
              "cleaned": "So the meeting moved to Wednesday at ten.",
              "copy": "So the meeting moved to Wednesday at ten.", "delivered": "cleaned"},
     "steps": {"transcribe": {"status": "ok", "sec": 1.2, "model": "large-v3-turbo"},
               "cleanup": {"status": "ok", "style": "light", "sec": 0.8},
               "paste": {"status": "pasted", "via": "portal"}}},
    {"id": "take-0002", "created_at": "2026-11-11T13:02:00Z", "client": "linux", "mode": "translate", "target": "ar",
     "app": {"name": "Firefox"}, "status": "ok", "audio_available": True, "audio_sec": 3.0,
     "text": {"spoken": "I'll send the report before the end of the day, and tell you if it's late",
              "translated": "سأرسل التقرير قبل نهاية اليوم، وسأخبرك إذا تأخر.",
              "cleaned": None, "copy": "سأرسل التقرير قبل نهاية اليوم، وسأخبرك إذا تأخر.", "delivered": "translated"},
     "steps": {"transcribe": {"status": "ok", "sec": 1.0}, "translate": {"status": "ok"},
               "paste": {"status": "pasted", "via": "portal"}}},
    {"id": "take-0003", "created_at": "2026-11-11T12:47:00Z", "client": "linux", "mode": "dictate", "target": None,
     "app": {"name": "Konsole"}, "status": "failed", "audio_available": True, "audio_sec": 6.0,
     "text": {"spoken": None, "translated": None, "cleaned": None, "copy": None},
     "steps": {"transcribe": {"status": "failed", "code": "unreachable"}}},
    {"id": "take-0004", "created_at": "2026-11-11T12:30:00Z", "client": "linux", "mode": "edit", "target": None,
     "app": {"name": "Kate"}, "status": "ok", "audio_available": True, "audio_sec": 2.0,
     "text": {"instruction": "make it polite", "spoken": "make it polite", "original": "send the draft by friday",
              "edited": "Could you send the draft by Friday, please?",
              "copy": "Could you send the draft by Friday, please?", "delivered": "edited"},
     "steps": {"edit": {"status": "ok"}, "paste": {"status": "pasted", "via": "portal"}}},
]


def make_controller(home: str, *, url: str = HOST_URL, server=None, pinned=True):
    """A real TakeController on a temp dictate.conf, server state injected (no probe)."""
    path = os.path.join(home, "dictate.conf")
    config = core.Config(app_url=url, password="", model="large-v3-turbo", language="auto", translate_target="ar",
                         cleanup="on", cleanup_style="light")
    config.save(path)
    credentials = conf.Credentials(SecretStore(MemorySecret()), path)
    credentials.set_secret(url, "sample-password")
    trust = tls.TrustStore()
    if pinned and url.startswith("https://"):
        conf.write_key("TLS_PIN", FINGERPRINT.pin, path)
    ctl = controller.TakeController(credentials, trust=trust, scheduler=controller.GLibScheduler(), notify=lambda *a, **k: None,
                                    log=lambda *a, **k: None, spawn=lambda fn, name: None)
    ctl.load_config()
    ctl.server = dict(server or SERVER)
    ctl.shortcut_state = {"mode": "toggle", "chords": dict(CHORDS)}
    ctl.paste_state = "ready"
    return ctl, credentials


def history_load(items=None):
    data = ITEMS if items is None else items
    return lambda config, console, query: {"state": "ok", "items": list(data), "console": console, "message": ""}


def history_act(log):
    def act(config, kind, dictation_id, **kwargs):
        log.append((kind, dictation_id, kwargs))
        return 204 if kind == "delete" else 200, {}
    return act


MICS = [{"name": "alsa_input.pci-0000_00_1f.3.analog-stereo", "label": "Built-in Audio", "default": True}]


# --------------------------------------------------------------------------- the pill (P8.2 part 2)
class SampleEngine:
    """A take for the pill captures and the render probe: only what `TakeController.view()` reads."""

    def __init__(self, mode="dictate", seconds=7.0, selection=""):
        self.mode, self.seconds, self.selection, self.instruction, self.target = mode, seconds, selection, "", None

    def elapsed(self):
        return self.seconds


PREVIEW_EN = {"state": "live", "stable": "So the meeting moved to Wednesday", "tentative": "at ten, and Sara…"}
PREVIEW_AR = {"state": "live", "stable": "تم نقل الاجتماع إلى يوم الأربعاء", "tentative": "الساعة العاشرة"}
DONE_TEXT = "So the meeting moved to Wednesday at ten."
ANSWER = core.AssistantReply(
    id="t1", status="done", understood="What did I decide about the vendor call?", model="sample-7b-instruct", sec=2.1,
    answer="You agreed to move the vendor call to Thursday at 15:00 and to send them the revised quote first. "
           "Sara takes the notes.",
    actions=[{"kind": "open", "label": "Open Recording", "path": "/#/recordings/r1"}],
    sources=[{"title": "Weekly sync · 10 Nov · 12:40", "t": None, "path": "/#/recordings/r1"}])


def pill_scenes():
    """(name, controller fields) for the approved pill / edit / assistant states."""
    from dictate_gtk4 import gtk3_helpers as g3
    idle = {"engine": None, "card": None, "_preview": None, "_last_result": None, "_assistant_reply": None,
            "mode": "dictate", "last_text": "", "message": ""}
    scenes = [
        ("listening", {"state": "listening", "engine": SampleEngine(seconds=7)}),
        ("preview", {"state": "listening", "engine": SampleEngine(seconds=9), "_preview": PREVIEW_EN}),
        ("preview-ar", {"state": "listening", "engine": SampleEngine(seconds=9), "_preview": PREVIEW_AR}),
        ("transcribing", {"state": "transcribing", "engine": SampleEngine(seconds=9)}),
        ("done", {"state": "done-pasted", "last_text": DONE_TEXT,
                  "_last_result": core.Result("done-pasted", text=DONE_TEXT, cleaned=True)}),
        ("error", {"state": "app-unreachable"}),
        ("edit-listening", {"state": "listening", "mode": "edit",
                            "engine": SampleEngine("edit", 3, selection="send the draft by friday")}),
        ("edit-replaced", {"state": "done-edited", "mode": "edit", "last_text": "Could you send the draft by Friday?",
                           "_last_result": core.Result("done-edited", text="Could you send the draft by Friday?",
                                                       transcript="send the draft by friday", edit=True)}),
        ("thinking", {"state": "thinking", "mode": "assistant", "_assistant_command": "What did I decide?",
                      "_assistant_reply": core.AssistantReply(id="t1", status="running",
                                                              understood="Search recordings · last 7 days")}),
        ("answer", {"state": "idle", "mode": "assistant", "_assistant_reply": ANSWER,
                    "card": g3.answer_card(ANSWER)}),
    ]
    return [(name, dict(idle, **fields)) for name, fields in scenes]


def show_scene(ctl, fields) -> None:
    for key, value in fields.items():
        setattr(ctl, key, value)
    ctl.refresh_pill()


# --------------------------------------------------------------------------- P5 S10 calls (#80-1/2/3 A)
TEAMS = {"id": "teams", "name": "Teams", "is_browser": False}
CHROME = {"id": "chrome", "name": "Google Chrome", "is_browser": True}


# The approved #79-8 notice (reused by 80-2) as the server sends it in `GET /api/consent` `text.en`.
CONSENT_TEXT = ("Recording other people? Tell everyone on the call or in the room that you're recording, and get their OK "
                "before you start. Recording laws differ by country and state — in some places everyone has to agree. A "
                "reminder, not legal advice. Shown once; dictation never asks.")


def call_view(state="idle", **kw):
    """A `calls.CallController.view()` dict with the mockup's values (Teams, Q4 launch sync, 12:04)."""
    view = {"state": state, "app": TEAMS, "title": "Q4 launch sync", "when": "10:00–10:45", "elapsed": 724,
            "ended_for": 0, "warning": None, "levels": (0.45, 0.8), "marks": 0, "consent_text": CONSENT_TEXT,
            "first_time": False, "cloud": None, "blocked": False, "reason": "", "job_url": "", "pending": 0,
            "detect": True, "detect_available": True}
    view.update(kw)
    return view


def call_scenes():
    """(name, view) for every call state the pill surface draws."""
    return [
        ("call-prompt", call_view("prompt")),
        ("call-prompt-browser", call_view("prompt", app=CHROME, title=None)),
        ("call-prompt-cloud", call_view("prompt", cloud="Groq")),
        ("call-prompt-first", call_view("prompt", first_time=True)),
        ("call-prompt-blocked", call_view("prompt", blocked=True)),
        ("call-prompt-manual", call_view("prompt", app=None, title=None)),
        ("call-notice", call_view("notice")),
        ("call-recording", call_view("recording")),
        ("call-others-silent", call_view("recording", warning="othersSilent", levels=(0.5, 0.0))),
        ("call-mic-quiet", call_view("recording", warning="micQuiet", levels=(0.0, 0.7))),
        ("call-ended", call_view("callEnded", ended_for=30)),
        ("call-uploading", call_view("uploading")),
        ("call-done", call_view("done", job_url="/#/job/j1")),
        ("call-failed", call_view("failed", reason="cannot reach the app at https://gpu-laptop.local:8443")),
    ]


class CallSurfaceController:
    """What LayerShellPill calls back, recorded (the call scenes don't need the take controller)."""

    def __init__(self):
        self.acted = []

    def card_action(self, action, arg=None):
        self.acted.append(("card", action))

    def pill_action(self, label):
        self.acted.append(("pill", label))

    def pill_cancel(self):
        self.acted.append(("pill", "×"))

    def card_key(self, key, control=False):
        self.acted.append(("key", key))
        return True


def show_call(surface, view) -> None:
    from dictate_gtk4 import gtk3_helpers as g3, pill
    model, card = pill.call_words(view)
    surface.render(model or g3.PillModel("", ""), state=f"call-{view['state']}", card=card,
                   levels=view.get("levels") if model is not None and model.bars else None)
