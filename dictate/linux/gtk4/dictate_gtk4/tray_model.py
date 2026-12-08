"""The tray menu as data (mini-gtk4-tray, P12-2): pure, so the DBusMenu layout is tested without a session bus.

Order (approved image): status header · Start Dictation / Translate into <target> / Edit Selection by Voice /
Ask Assistant, each with its shortcut · Copy Last Transcript · Dictation History… · Open Whisper ASR · Settings… ·
Quit Whisper Dictate. Text-free (W5): the menu is readable by every process in the session, so no transcript, no
answer and no window title ever goes into a label. `Last transcript` and `Shortcut Mode ›` are gone (mode lives in
Settings). Live-take rows (Stop and Transcribe, Cancel) and the item 6 rows (Review Certificate…, Pair Again…) replace
or join these only when they apply.
"""
from __future__ import annotations

import dictate_core as core

ICONS = {"start": "audio-input-microphone-symbolic", "translate": "preferences-desktop-locale-symbolic",
         "edit": "document-edit-symbolic", "assistant": "dialog-question-symbolic", "copy": "edit-copy-symbolic",
         "history": "document-open-recent-symbolic", "console": "internet-web-browser-symbolic",
         "settings": "preferences-system-symbolic", "quit": "application-exit-symbolic",
         "cancel": "process-stop-symbolic", "retry": "view-refresh-symbolic",
         "certificate": "security-medium-symbolic", "pair": "network-wired-symbolic",
         "call": "media-record-symbolic", "mark": "bookmark-new-symbolic", "stop": "media-playback-stop-symbolic",
         "folder": "folder-open-symbolic"}
_MODIFIER_KEYS = {"Meta": "Super", "Ctrl": "Control", "Alt": "Alt", "Shift": "Shift"}
LIVE = ("transcribing", "limit-reached", "cleaning-up", "editing")
CALL_LIVE = ("recording", "callEnded")              # P5 S10: the mic is the call's


def dbus_shortcut(chord: str) -> list[list[str]]:
    """`Meta+Ctrl+D` → [["Super", "Control", "d"]] (the dbusmenu `shortcut` property, aas). [] for a lone key (the
    listener's, not a key the menu could press) or anything that does not parse."""
    if not chord or core.is_single_key(chord):
        return []
    try:
        parts = core.parse_chord(chord)
    except Exception:                                  # noqa: BLE001 — a bad chord only loses its hint
        return []
    if not parts:
        return []
    out = [_MODIFIER_KEYS.get(p, p) for p in parts[:-1]]
    key = parts[-1]
    out.append(key.lower() if len(key) == 1 else key)
    return [out]


def menu_items(state: str = "idle", *, header: str = "Whisper Dictate", chords: dict | None = None,
               target: str = core.DEFAULT_TRANSLATE_TARGET, has_last_text: bool = False, can_retry: bool = False,
               reachable: bool | None = True, certificate: str = "", assistant: bool | None = True,
               sign_in_refused: bool = False, call: dict | None = None) -> list[dict]:
    """[{id, label, enabled, icon, shortcut, kind}] — `kind` is item | separator | header. `call` is the call view
    (P5 S10, #80-4); only its state, timer, pending count and MEETING_DETECT reach a label (W5: no event title)."""
    chords = dict(chords or {})
    call_state = (call or {}).get("state", "idle")
    on_call = call_state in CALL_LIVE
    if on_call:
        header = f"● Recording call · {core.mmss(call.get('elapsed') or 0)}"
    listening = state == "listening"
    busy = state in LIVE
    blocked = bool(certificate)                       # 77-12: certificate changed / not trusted → Start disabled
    offline = reachable is False
    can_start = not busy and not blocked and not offline and not on_call
    rows: list[dict] = [{"id": "header", "label": header, "enabled": False, "kind": "header"}]
    if on_call:
        rows.append({"id": "call_mark", "label": "Add Mark", "icon": ICONS["mark"]})
        rows.append({"id": "call_stop", "label": "Stop Recording Call", "icon": ICONS["stop"]})
    if certificate:
        rows.append({"id": "certificate", "label": "Review Certificate…", "icon": ICONS["certificate"]})
    if sign_in_refused:
        rows.append({"id": "pair", "label": "Pair Again…", "icon": ICONS["pair"]})
    if offline and not certificate:
        rows.append({"id": "try_again", "label": "Try Again", "icon": ICONS["retry"]})
    rows.append({"id": "sep1", "kind": "separator"})
    if listening:
        rows.append({"id": "start", "label": "Stop and Transcribe", "icon": ICONS["start"],
                     "shortcut": dbus_shortcut(chords.get("dictate", ""))})
        rows.append({"id": "cancel", "label": "Cancel", "icon": ICONS["cancel"]})
    else:
        label = {"cleaning-up": "Cleaning up…", "editing": "Editing…"}.get(state, "Transcribing…") if busy \
            else "Start Dictation"
        rows.append({"id": "start", "label": label, "enabled": can_start, "icon": ICONS["start"],
                     "shortcut": dbus_shortcut(chords.get("dictate", ""))})
    idle_ok = can_start and not listening
    rows.append({"id": "translate", "label": f"Translate into {core.translate_target_display_name(target)}",
                 "enabled": idle_ok, "icon": ICONS["translate"], "shortcut": dbus_shortcut(chords.get("translate", ""))})
    rows.append({"id": "edit", "label": "Edit Selection by Voice", "enabled": idle_ok, "icon": ICONS["edit"],
                 "shortcut": dbus_shortcut(chords.get("edit", ""))})
    if assistant is not False:
        rows.append({"id": "assistant", "label": "Ask Assistant", "enabled": idle_ok, "icon": ICONS["assistant"],
                     "shortcut": dbus_shortcut(chords.get("assistant", ""))})
    if call is not None and not on_call and not offline:
        free = call_state in ("idle", "prompt", "done", "failed") and not listening and not busy and not blocked
        rows.append({"id": "call_record", "label": "Record a Call", "enabled": free and not call.get("blocked"),
                     "icon": ICONS["call"]})
        rows.append({"id": "call_detect", "label": "Ask to Record Calls", "toggle": bool(call.get("detect"))})
    if (call or {}).get("pending"):
        rows.append({"id": "call_retry", "label": f"Retry Call Upload ({int(call['pending'])})",
                     "enabled": call_state in ("idle", "done", "failed"), "icon": ICONS["retry"]})
        rows.append({"id": "call_show", "label": "Show Unsent Calls", "icon": ICONS["folder"]})
    rows.append({"id": "sep2", "kind": "separator"})
    if can_retry and not listening and not busy:
        rows.append({"id": "retry", "label": "Retry Last Take", "enabled": not blocked, "icon": ICONS["retry"]})
    rows.append({"id": "copy", "label": "Copy Last Transcript", "enabled": bool(has_last_text), "icon": ICONS["copy"]})
    rows.append({"id": "history", "label": "Dictation History…", "icon": ICONS["history"]})
    rows.append({"id": "sep3", "kind": "separator"})
    rows.append({"id": "console", "label": "Open Whisper ASR", "icon": ICONS["console"]})
    rows.append({"id": "settings", "label": "Settings…", "icon": ICONS["settings"]})
    rows.append({"id": "sep4", "kind": "separator"})
    rows.append({"id": "quit", "label": "Quit Whisper Dictate", "icon": ICONS["quit"]})
    for item in rows:
        item.setdefault("kind", "item")
        item.setdefault("enabled", True)
        item.setdefault("icon", "")
        item.setdefault("shortcut", [])
    return rows


def numbered(rows: list[dict]) -> dict[int, dict]:
    """Stable dbusmenu ids (1..n; 0 is the root). The same id always maps to the same row id."""
    return {index + 1: row for index, row in enumerate(rows)}


def properties(row: dict) -> dict:
    """The dbusmenu properties of one row, as plain Python (the bus layer wraps them in variants)."""
    if row.get("kind") == "separator":
        return {"type": "separator"}
    props = {"label": row.get("label", "").replace("_", "__"), "enabled": bool(row.get("enabled", True))}
    if row.get("kind") == "header":
        props["enabled"] = False
    if row.get("icon"):
        props["icon-name"] = row["icon"]
    if row.get("shortcut"):
        props["shortcut"] = row["shortcut"]
    if "toggle" in row:                                 # dbusmenu checkmark (Ask to Record Calls)
        props["toggle-type"] = "checkmark"
        props["toggle-state"] = 1 if row["toggle"] else 0
    return props



def icon_state(state: str, *, offline: bool = False, mode: str = "dictate", certificate: bool = False) -> str:
    if certificate:
        return "error"
    if offline:
        return "offline"
    if state == "listening":
        return "translating" if mode == "translate" else "listening"
    if state in ("transcribing", "limit-reached", "editing"):
        return "transcribing"
    if state == "cleaning-up":
        return "cleaning"
    return "idle"
