#!/usr/bin/env python3
"""P12 exploration · illustrative. Builds mockups/p12-toolkit-compare.html (self-contained: fonts inlined as base64).

A 3x2 grid: rows = KDE Plasma 6 / GNOME 47+, columns = GTK 3 / GTK 4 + libadwaita / Qt 6 + Kirigami.
Each cell is a small "screen" (wallpaper, the desktop's panel or top bar with the tray area) holding the same three
windows: Dictation history (one take opened, one Arabic take), a small Settings window, a transcript with chat bubbles
(#78-1 C). Query: ?desk=kde|gnome|all  &dark. Hand-drawn approximations of each toolkit's default look. Sample data.
Run: python3 design/whisper-ui/tools/p12-build.py   (no installs; reads the woff2 files from web/dist/assets)
"""
import base64, glob, os, html

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
ASSETS = os.path.join(ROOT, "web/dist/assets")
OUT = os.path.join(ROOT, "design/whisper-ui/mockups/p12-toolkit-compare.html")


def font(prefix):
    path = sorted(glob.glob(os.path.join(ASSETS, prefix + "*.woff2")))[0]
    return base64.b64encode(open(path, "rb").read()).decode()


AR_RANGE = "U+0600-06FF,U+0750-077F,U+0870-088E,U+0890-0891,U+0898-08E1,U+08E3-08FF,U+200C-200E,U+2010-2011,U+204F,U+2E41,U+FB50-FDFF,U+FE70-FE74,U+FE76-FEFC"
FONTS = ""
for fam, pre, w in [("P12 Noto", "noto-sans-arabic-latin-400", 400), ("P12 Noto", "noto-sans-arabic-latin-600", 600),
                    ("P12 Noto", "noto-sans-arabic-latin-600", 700),
                    ("P12 Inter", "inter-latin-400", 400), ("P12 Inter", "inter-latin-600", 600), ("P12 Inter", "inter-latin-700", 700)]:
    FONTS += f"@font-face{{font-family:'{fam}';font-weight:{w};src:url(data:font/woff2;base64,{font(pre)}) format('woff2');}}\n"
for fam in ("P12 Noto", "P12 Inter"):
    for pre, w in [("noto-sans-arabic-arabic-400", 400), ("noto-sans-arabic-arabic-600", 600), ("noto-sans-arabic-arabic-600", 700)]:
        FONTS += f"@font-face{{font-family:'{fam}';font-weight:{w};unicode-range:{AR_RANGE};src:url(data:font/woff2;base64,{font(pre)}) format('woff2');}}\n"

# ---------------------------------------------------------------- icons (16 px, symbolic, currentColor)
def ic(d, size=16, sw=1.5, fill=False):
    f = 'fill="currentColor" stroke="none"' if fill else f'fill="none" stroke="currentColor" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"'
    return f'<svg class="i" width="{size}" height="{size}" viewBox="0 0 16 16" aria-hidden="true"><g {f}>{d}</g></svg>'

I = {
    "search": ic('<circle cx="6.8" cy="6.8" r="4.3"/><path d="M10 10l3.8 3.8"/>'),
    "copy": ic('<rect x="5.5" y="5.5" width="8" height="8.5" rx="1.5"/><path d="M3.5 10.5h-.5A1 1 0 0 1 2 9.5V3a1 1 0 0 1 1-1h6.5a1 1 0 0 1 1 1v.5"/>'),
    "more": ic('<circle cx="8" cy="3.2" r="1.3"/><circle cx="8" cy="8" r="1.3"/><circle cx="8" cy="12.8" r="1.3"/>', fill=True),
    "menu": ic('<path d="M2.5 4h11M2.5 8h11M2.5 12h11"/>'),
    "down": ic('<path d="M4 6l4 4 4-4"/>'),
    "up": ic('<path d="M4 10l4-4 4 4"/>'),
    "right": ic('<path d="M6 4l4 4-4 4"/>'),
    "check": ic('<path d="M3 8.5l3.2 3L13 4.5"/>', sw=1.8),
    "warn": ic('<path d="M8 2.2L14.5 13.5h-13z"/><path d="M8 6.5v3.2M8 11.6v.1"/>'),
    "x": ic('<path d="M4 4l8 8M12 4l-8 8"/>', sw=1.6),
    "xcirc": ic('<circle cx="8" cy="8" r="6"/><path d="M5.8 5.8l4.4 4.4M10.2 5.8l-4.4 4.4"/>'),
    "trash": ic('<path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 9h5.8l.6-9"/>'),
    "redo": ic('<path d="M12.5 8a4.5 4.5 0 1 1-1.3-3.2M12.5 2.8v2.6h-2.6"/>'),
    "mic": ic('<rect x="6" y="2" width="4" height="7.5" rx="2"/><path d="M3.8 8a4.2 4.2 0 0 0 8.4 0M8 12.2V14"/>'),
    "gear": ic('<circle cx="8" cy="8" r="2.2"/><path d="M8 1.8v1.7M8 12.5v1.7M1.8 8h1.7M12.5 8h1.7M3.6 3.6l1.2 1.2M11.2 11.2l1.2 1.2M3.6 12.4l1.2-1.2M11.2 4.8l1.2-1.2"/>'),
    "doc": ic('<path d="M4 2h5.5L12 4.5V14H4z"/><path d="M6 7.5h4M6 10h4"/>'),
    "clear": ic('<path d="M3 13h10M5 10.5l6-6.5 2 2-6 6.5H5z"/>'),
    "wave": '<svg class="i" width="16" height="16" viewBox="0 0 18 18" aria-hidden="true"><path d="M2 7.5v3M5.5 5v8M9 2.5v13M12.5 5v8M16 7.5v3" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/></svg>',
    "vol": ic('<path d="M2.5 6h2.5l3.5-3v10L5 10H2.5z"/><path d="M11 5.5a3.5 3.5 0 0 1 0 5M12.8 3.6a6 6 0 0 1 0 8.8"/>'),
    "wifi": ic('<path d="M1.8 6a9 9 0 0 1 12.4 0M4 8.4a5.8 5.8 0 0 1 8 0M6.2 10.8a2.6 2.6 0 0 1 3.6 0"/><circle cx="8" cy="13" r=".6"/>'),
    "bat": ic('<rect x="1.5" y="5" width="11.5" height="6" rx="1.2"/><path d="M14.5 7v2"/><rect x="3" y="6.5" width="6.5" height="3" rx=".4" fill="currentColor" stroke="none"/>'),
    "power": ic('<path d="M8 2v5.5"/><path d="M4.6 4.2a5 5 0 1 0 6.8 0"/>'),
    "caret": ic('<path d="M4.5 9.5L8 6l3.5 3.5"/>'),
    "bell": ic('<path d="M4 11V7a4 4 0 0 1 8 0v4l1 1.2H3z"/><path d="M6.8 13.8h2.4"/>'),
}

# ---------------------------------------------------------------- sample data
TAKES = [
    dict(day="Today", t="13:21", app="Thunderbird", mode="Dictate", dur="6.2 s", st="Pasted", tone="ok", why="",
         text="Thanks Sara, I'll send the revised quote for the garden fence by Friday, including the extra side gate."),
    dict(day="Today", t="12:58", app="Element", mode="Dictate", dur="4.8 s", st="Pasted as spoken", tone="warn",
         why="clean-up timed out (15 s)", open=True,
         text="can we move the supplier call to thursday at ten the tuesday slot clashes with the school run"),
    dict(day="Today", t="11:40", app="Kate", mode="Dictate · Arabic", dur="5.5 s", st="Copied", tone="ok", why="", rtl=True,
         text="سأرسل لك جدول الاجتماع غدًا صباحًا بعد مراجعته مع الفريق."),
    dict(day="Yesterday", t="18:13", app="Firefox", mode="Dictate", dur="9.1 s", st="Failed", tone="bad",
         why="worker offline · audio kept", empty=True,
         text="No text — the worker was offline. The 9.1 s of audio is kept."),
]
STEPS = [("ok", "Transcribed", "Turbo · 0.9 s"), ("warn", "Clean-up timed out", "15 s"), ("ok", "Pasted into Element", "via wtype")]
BUBBLES = [("Sara", "l", "s1", False, "The fence posts arrive Tuesday; we need two volunteers for the morning."),
           ("You", "r", "me", False, "I can do Tuesday morning. I'll bring the post-hole digger."),
           ("Omar", "l", "s2", True, "وأنا أستطيع المساعدة بعد الظهر إذا احتجتم.")]

e = html.escape
TONE_ICON = {"ok": "check", "warn": "warn", "bad": "xcirc", "busy": "redo"}

# ---------------------------------------------------------------- the matrix
CELLS = {
    ("kde", "gtk3"): dict(skin="s-breezegtk", deco="kwin", font="noto",
        h="GTK 3 + Breeze-GTK", sub="Today’s Whisper Dictate toolkit. KDE paints GTK 3 with its Breeze-GTK theme; KWin draws the title bar.",
        tray=("yes", "Tray icon: yes, AppIndicator → StatusNotifierItem (as today)")),
    ("kde", "adw"): dict(skin="s-adw", deco="adw-full", font="noto",
        h="GTK 4 + libadwaita", sub="GNOME’s look on KDE: libadwaita ignores Breeze and the KDE accent and draws its own title bar (CSD). Font and min/max buttons come from KDE’s settings.",
        tray=("code", "Tray icon: GTK 4 has no tray API; we’d write our own StatusNotifierItem over D-Bus")),
    ("kde", "kiri"): dict(skin="s-kiri", deco="kwin", font="noto",
        h="Qt 6 + QML / Kirigami", sub="Native on KDE: Breeze widgets, the KDE accent colour, KWin title bar, System Settings-style form with Apply.",
        tray=("yes", "Tray icon: yes, Qt’s QSystemTrayIcon is a native StatusNotifierItem")),
    ("gnome", "gtk3"): dict(skin="s-adwgtk3", deco="gtk3csd", font="inter",
        h="GTK 3 + Adwaita (GTK 3)", sub="On GNOME the same GTK 3 app gets the legacy GTK 3 Adwaita theme: grey gradients, a plain title bar drawn by GTK, close button only.",
        tray=("ext", "Tray icon: hidden on stock GNOME; shows only with the AppIndicator extension (Ubuntu ships it)")),
    ("gnome", "adw"): dict(skin="s-adw", deco="adw-close", font="inter",
        h="GTK 4 + libadwaita", sub="Home turf: identical to the KDE row except the font and the window controls (close only, GNOME’s default).",
        tray=("ext", "Tray icon: none on stock GNOME; AppIndicator extension + our own D-Bus code")),
    ("gnome", "kiri"): dict(skin="s-fusion", deco="qtadw", font="inter",
        h="Qt 6 + QML / Kirigami", sub="Without KDE’s platform theme Qt falls back to Fusion widgets (square-ish, grey) with Qt’s own Adwaita-style decoration. With the KDE Flatpak runtime it shows Breeze instead.",
        tray=("ext", "Tray icon: hidden on stock GNOME; AppIndicator extension needed")),
}
DESK = {"kde": "KDE Plasma 6 · Breeze", "gnome": "GNOME 47+ · Adwaita"}
COLS = [("gtk3", "Today’s toolkit"), ("adw", ""), ("kiri", "")]


def status(tk, take):
    tone, word = take["tone"], take["st"]
    return f'<span class="st st-{tone}">{I[TONE_ICON[tone]]}<b>{e(word)}</b></span>'


def chrome(desk, deco, title, sub="", hb_left="", hb_right="", sheet=False):
    """The window's title bar: KWin SSD, GTK 3 CSD, libadwaita header bar (content inside) or Qt's Adwaita decoration."""
    if deco == "kwin":
        return (f'<div class="tb tb-kwin"><span class="tb-ic">{I["wave"]}</span><span class="tb-t">{e(title)}</span>'
                f'<span class="tb-btns"><i class="kb">{I["down"]}</i><i class="kb">{I["up"]}</i><i class="kb kb-x">{I["x"]}</i></span></div>')
    if deco == "gtk3csd":
        return (f'<div class="tb tb-gtk3"><span class="tb-t">{e(title)}</span>'
                f'<span class="tb-btns"><i class="gb">{I["x"]}</i></span></div>')
    if deco == "qtadw":
        return (f'<div class="tb tb-qtadw"><span class="tb-t">{e(title)}</span>'
                f'<span class="tb-btns"><i class="ab">{I["x"]}</i></span></div>')
    # libadwaita: the header bar IS the title bar; content (buttons, title) sits inside it
    ctrls = f'<i class="ab">{I["down"]}</i><i class="ab">{I["up"]}</i><i class="ab">{I["x"]}</i>' if deco == "adw-full" else f'<i class="ab">{I["x"]}</i>'
    t = f'<span class="tb-t">{e(title)}</span>' + (f'<span class="tb-s">{e(sub)}</span>' if sub else "")
    return (f'<div class="tb tb-adw"><span class="hb-l">{hb_left}</span><span class="tb-tt">{t}</span>'
            f'<span class="hb-r">{hb_right}<span class="tb-btns">{ctrls}</span></span></div>')


def btn(label, cls="", icon=None):
    ic_ = I[icon] if icon else ""
    return f'<span class="btn {cls}">{ic_}{"<span>" + e(label) + "</span>" if label else ""}</span>'


def combo(label):
    return f'<span class="btn combo"><span>{e(label)}</span>{I["down"]}</span>'


def switch(on=True):
    return f'<span class="sw{" on" if on else ""}" role="img" aria-label="{"on" if on else "off"}"><i></i></span>'


def take_row(tk, t):
    textcls = "tx" + (" rtl" if t.get("rtl") else "") + (" none" if t.get("empty") else "")
    dir_ = ' dir="rtl" lang="ar"' if t.get("rtl") else ""
    meta = f'{e(t["app"])} · Linux · {e(t["mode"])} · {e(t["dur"])}'
    why = f'<span class="why"> · {e(t["why"])}</span>' if t["why"] else ""
    main_btn = btn("Re-transcribe…" if t.get("empty") else "Copy", "flat" if tk == "adw" else "", None if tk == "adw" else ("redo" if t.get("empty") else "copy"))
    if tk == "kiri":
        main_btn = btn("Re-transcribe…" if t.get("empty") else "Copy", "tool", "redo" if t.get("empty") else "copy")
    more = f'<span class="btn icon {"flat" if tk == "adw" else ("tool" if tk == "kiri" else "")}" aria-label="More">{I["more"]}</span>'
    chev = f'<span class="chev{" open" if t.get("open") else ""}">{I["right"]}</span>' if tk == "adw" else ""
    head = (f'<div class="rw-h"><div class="rw-main"><div class="{textcls}"{dir_}>{e(t["text"])}</div>'
            f'<div class="meta"><span class="time">{e(t["t"])}</span> · {meta} · {status(tk, t)}{why}</div></div>'
            f'<div class="rw-act">{main_btn}{more}{chev}</div></div>')
    body = ""
    if t.get("open"):
        steps = "".join(f'<li class="st-{s}">{I[TONE_ICON[s]]}<b>{e(w)}</b> <span class="dim">{e(d)}</span></li>' for s, w, d in STEPS)
        body = (f'<div class="rw-open">'
                f'<div class="kv"><div class="k">Spoken <span class="tag">pasted</span></div><div class="v"><span>{e(t["text"])}</span>{btn("Copy", "flat sm" if tk == "adw" else ("tool sm" if tk == "kiri" else "sm"), "copy")}</div></div>'
                f'<div class="kv"><div class="k">Cleaned up</div><div class="v"><span class="dim it">Not cleaned — timed out after 15 s</span></div></div>'
                f'<div class="kv"><div class="k">Steps</div><div class="v"><ul class="steps">{steps}</ul></div></div>'
                f'<div class="kv"><div class="k">Take</div><div class="v dim">Element · Whisper Dictate 0.2 on Linux · 4.8 s audio</div></div>'
                f'<div class="bar">{btn("Re-transcribe…", "", "redo")}{btn("Re-run clean-up", "")}<span class="sp"></span>{btn("Delete", "destructive", "trash")}</div>'
                f'</div>')
    return f'<div class="rw{" is-open" if t.get("open") else ""}">{head}{body}</div>'


def take_lists(tk):
    out, day = "", None
    for t in TAKES:
        if t["day"] != day:
            if day is not None:
                out += '</div>'
            day = t["day"]
            out += f'<div class="sect">{e(day)}</div><div class="list">'
        out += take_row(tk, t)
    return out + '</div>'


def history_window(desk, tk, c):
    deco = c["deco"]
    if tk == "adw":
        bar = chrome(desk, deco, "Dictation", "4 takes [sample]",
                     hb_left=btn("", "flat icon", "search") + btn("", "flat icon", "menu").replace("btn flat icon", "btn flat icon hide"),
                     hb_right=btn("", "flat icon", "menu"))
        body = (f'<div class="adw-body"><div class="clamp">'
                f'<div class="filters">{combo("All modes")}{combo("All apps")}<span class="sp"></span>{btn("Clear History…", "flat destructive-text")}</div>'
                f'{take_lists(tk)}</div></div>')
        return f'<div class="win win-hist">{bar}{body}</div>'
    if tk == "kiri":
        side = ("<nav class='kside'><div class='ksearch'>" + I["search"] + "<span>Search…</span></div>"
                f"<a class='on'>{I['mic']}Dictation</a><a>{I['doc']}Recordings</a><a>{I['gear']}Settings</a></nav>")
        header = (f'<div class="kpage-h"><h4>Dictation</h4><span class="sp"></span>'
                  f'<span class="field">{I["search"]}<span>Search takes…</span></span>{btn("Clear History…", "tool", "clear")}</div>')
        body = (f'<div class="kbody">{side}<div class="kpage">{header}'
                f'<div class="filters">{combo("All modes")}{combo("All apps")}</div>{take_lists(tk)}</div></div>')
        return f'<div class="win win-hist">{chrome(desk, deco, "Dictation — Whisper Dictate")}{body}</div>'
    # GTK 3
    body = (f'<div class="g3-body"><div class="filters"><span class="field">{I["search"]}<span>Search takes</span></span>'
            f'{combo("All modes")}{combo("All apps")}<span class="sp"></span>{btn("Clear history…")}</div>{take_lists(tk)}</div>')
    return f'<div class="win win-hist">{chrome(desk, deco, "Whisper Dictate — Dictation")}{body}</div>'


def settings_window(desk, tk, c):
    deco = c["deco"]
    if tk == "adw":
        rows = (f'<div class="row"><div class="rt"><b>Keep dictation history</b><span>Every take, even when clean-up or paste fails</span></div>{switch(True)}</div>'
                f'<div class="row"><div class="rt"><b>Dictation key</b></div><span class="kbd">Right Alt</span></div>'
                f'<div class="row"><div class="rt"><b>Clean-up style</b></div><span class="dim">Per app</span>{I["down"]}</div>'
                f'<div class="row"><div class="rt"><b>Language</b></div><span class="dim">Auto-detect</span>{I["down"]}</div>')
        return (f'<div class="win win-set">{chrome(desk, deco, "Preferences")}<div class="adw-body set">'
                f'<div class="sect">Dictation</div><div class="list">{rows}</div>'
                f'<div class="hint">Changes apply at once.</div></div></div>')
    if tk == "kiri":
        form = (f'<div class="form"><label>Keep history:</label><div>{switch(True)} <span class="dim">Every take, even when paste fails</span></div>'
                f'<label>Dictation key:</label><div><span class="kbd">Right Alt</span>{btn("Change…", "")}</div>'
                f'<label>Clean-up style:</label><div>{combo("Per app")}</div>'
                f'<label>Language:</label><div>{combo("Auto-detect")}</div></div>')
        foot = f'<div class="foot">{btn("Help", "", None)}{btn("Defaults", "")}<span class="sp"></span>{btn("Reset", "")}{btn("Apply", "default", "check")}</div>'
        return (f'<div class="win win-set">{chrome(desk, deco, "Settings — Whisper Dictate")}'
                f'<div class="kset"><div class="kpage-h sm"><h4>Dictation</h4></div>{form}{foot}</div></div>')
    side = "".join(f'<a class="{"on" if n == "Shortcuts" else ""}">{n}</a>' for n in ["Connection", "Shortcuts", "Language & Model", "Clean up", "Recording", "Paste"])
    rows = (f'<div class="row"><div class="rt"><b>Keep dictation history</b><span>Every take, even when paste fails</span></div>{switch(True)}</div>'
            f'<div class="row"><div class="rt"><b>Dictation key</b></div><span class="kbd">Right Alt</span>{btn("Change", "")}</div>'
            f'<div class="row"><div class="rt"><b>Clean-up style</b></div>{combo("Per app")}</div>')
    return (f'<div class="win win-set">{chrome(desk, deco, "Whisper Dictate — Settings")}<div class="g3-set">'
            f'<nav class="g3side">{side}</nav><div class="g3c"><div class="sect">Shortcuts</div><div class="list">{rows}</div></div></div>'
            f'<div class="foot"><span class="sp"></span>{btn("Close")}{btn("Apply", "suggested")}</div></div>')


def bubbles_window(desk, tk, c):
    deco = c["deco"]
    title = "Garden committee"
    bl = ""
    for name, side, slot, rtl, text in BUBBLES:
        d = ' dir="rtl" lang="ar"' if rtl else ""
        bl += (f'<div class="bub {side} {slot}"><div class="who">{e(name)} <span class="dim">{"10:0" + str(BUBBLES.index((name, side, slot, rtl, text)) + 2)}</span></div>'
               f'<div class="bb"{d}>{e(text)}</div></div>')
    if tk == "adw":
        return f'<div class="win win-bub">{chrome(desk, deco, title, "Transcript")}<div class="adw-body bubs">{bl}</div></div>'
    return f'<div class="win win-bub">{chrome(desk, deco, title + " — Transcript")}<div class="bubs">{bl}</div></div>'


def kde_panel(tk):
    tray_ic = f'<span class="tray-me" title="Whisper Dictate">{I["wave"]}</span>'
    return (f'<div class="kpanel"><span class="kp-launch"><svg class="i" width="18" height="18" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M5 5.2v5.6M5 8l3.5-2.8M5 8l3.5 2.8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg></span>'
            f'<span class="kp-task">{I["doc"]}</span><span class="kp-task on">{I["wave"]}</span><span class="kp-task">{I["search"]}</span>'
            f'<span class="sp"></span><span class="kp-tray">{tray_ic}{I["vol"]}{I["wifi"]}{I["bat"]}{I["bell"]}<span class="kp-car">{I["caret"]}</span></span>'
            f'<span class="kp-clock"><b>13:24</b><small>12/11/2026</small></span></div>')


def gnome_bar(tk):
    return (f'<div class="gbar"><span class="g-act"><i class="on"></i><i></i><i></i></span><span class="sp"></span>'
            f'<span class="g-clock">Wed 12 Nov  13:24</span><span class="sp"></span>'
            f'<span class="g-slot" title="No tray area on stock GNOME">no tray</span>'
            f'<span class="g-sys">{I["wifi"]}{I["vol"]}{I["bat"]}{I["power"]}</span></div>')


def cell(desk, tk):
    c = CELLS[(desk, tk)]
    kind, tray = c["tray"]
    cap = (f'<header class="cap"><h3>{e(c["h"])}<span class="on-desk">on {e(DESK[desk])}</span></h3>'
           f'<p>{e(c["sub"])}</p><p class="trayline t-{kind}">{e(tray)}</p></header>')
    wins = (f'<div class="wins">{history_window(desk, tk, c)}<div class="row2">{settings_window(desk, tk, c)}{bubbles_window(desk, tk, c)}</div></div>')
    screen = (gnome_bar(tk) if desk == "gnome" else "") + wins + (kde_panel(tk) if desk == "kde" else "")
    return (f'<section class="cell d-{desk} tk-{tk} {c["skin"]} f-{c["font"]}" id="cell-{desk}-{tk}">{cap}'
            f'<div class="screen">{screen}</div></section>')


def desk_row(desk):
    cells = "".join(cell(desk, tk) for tk, _ in COLS)
    return (f'<div class="desk desk-{desk}" id="desk-{desk}"><h2>{e(DESK[desk])}'
            f'<span>{"panel at the bottom, system tray at its right end" if desk == "kde" else "top bar; no system tray unless an AppIndicator extension is installed"}</span></h2>'
            f'<div class="grid">{cells}</div></div>')


CSS = r"""
*{box-sizing:border-box;margin:0;padding:0}
body{background:#d9dbde;color:#1b1d20;font:14px/1.4 'P12 Inter',system-ui,sans-serif;padding:28px 32px 40px}
body.dark{background:#0f1012;color:#e6e7e9}
.top{display:flex;align-items:baseline;gap:18px;margin-bottom:6px}
.top h1{font-size:26px;font-weight:700}
.badge{font-weight:700;font-size:13px;background:#7a4bd1;color:#fff;border-radius:6px;padding:3px 9px}
.top p{font-size:14px;opacity:.75}
.desk{margin-top:22px}
.desk h2{font-size:20px;font-weight:700;margin-bottom:10px;display:flex;gap:14px;align-items:baseline}
.desk h2 span{font-size:14px;font-weight:400;opacity:.7}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:24px}
.cell{display:flex;flex-direction:column}.cap{margin-bottom:10px;min-height:118px}
.screen{flex:1}
.cap h3{font-size:18px;font-weight:700}
.cap h3 .on-desk{font-size:13px;font-weight:400;opacity:.65;margin-left:10px}
.cap p{font-size:13.5px;opacity:.85;margin-top:3px;max-width:780px}
.cap .trayline{font-weight:600;opacity:1;display:inline-block;padding:2px 8px;border-radius:5px;margin-top:6px;font-size:13px}
.t-yes{background:#d6f0dd;color:#124d24}.t-code{background:#fbe8c8;color:#5c3700}.t-ext{background:#f7d9d6;color:#6e1610}
body.dark .t-yes{background:#163a22;color:#a8e8b9}body.dark .t-code{background:#3e2c0c;color:#f6d395}body.dark .t-ext{background:#40191a;color:#f4b6b0}
.foot-note{margin-top:22px;font-size:13px;opacity:.75;max-width:2400px}
.i{display:inline-block;vertical-align:middle;flex:none}
.sp{flex:1}

/* ---------- the screen: wallpaper + desktop chrome ---------- */
.screen{border-radius:10px;overflow:hidden;position:relative;display:flex;flex-direction:column}
.d-kde .screen{background:linear-gradient(160deg,#a9c6e4 0%,#d7c3e8 55%,#f2d3c4 100%)}
body.dark .d-kde .screen{background:linear-gradient(160deg,#16243a 0%,#2b1f3d 55%,#3a2528 100%)}
.d-gnome .screen{background:linear-gradient(170deg,#8fb4e8 0%,#5f8fd6 50%,#3a6cc2 100%)}
body.dark .d-gnome .screen{background:linear-gradient(170deg,#1a2a4a 0%,#14213a 50%,#0d1628 100%)}
.wins{padding:18px 18px 16px;display:flex;flex-direction:column;gap:16px;flex:1}
.row2{display:grid;grid-template-columns:1.25fr 1fr;gap:16px;align-items:start}

/* KDE Plasma 6 floating panel (bottom) */
.kpanel{margin:0 10px 8px;height:44px;border-radius:8px;display:flex;align-items:center;gap:4px;padding:0 8px;
  background:rgba(239,240,241,.94);color:#232629;box-shadow:0 2px 8px rgba(0,0,0,.18);border:1px solid rgba(0,0,0,.08)}
body.dark .kpanel{background:rgba(32,35,38,.94);color:#fcfcfc;border-color:rgba(255,255,255,.08)}
.kp-launch{width:36px;height:36px;display:grid;place-items:center}
.kp-task{width:40px;height:36px;display:grid;place-items:center;border-radius:4px;opacity:.85}
.kp-task.on{background:rgba(61,174,233,.18);box-shadow:inset 0 -3px 0 #3daee9}
.kp-tray{display:flex;gap:12px;align-items:center;padding:0 6px}
.tray-me{display:grid;place-items:center;width:28px;height:28px;border-radius:5px;outline:2px dashed #e0457b;outline-offset:1px}
.kp-clock{display:flex;flex-direction:column;align-items:center;line-height:1.1;font:12.5px 'P12 Noto';padding:0 6px}
.kp-clock small{font-size:10.5px;opacity:.8}
/* GNOME top bar */
.gbar{height:32px;background:#000;color:#fff;display:flex;align-items:center;padding:0 8px;font:600 13.5px 'P12 Inter'}
.g-act{display:flex;gap:5px;align-items:center;padding:6px 10px;border-radius:99px;background:rgba(255,255,255,.12)}
.g-act i{width:7px;height:7px;border-radius:9px;background:rgba(255,255,255,.6)}
.g-act i.on{width:28px;background:#fff}
.g-slot{font-weight:600;font-size:11.5px;border:1.5px dashed #ff8fa3;color:#ffc4cf;border-radius:6px;padding:1px 7px;margin-right:8px}
.g-sys{display:flex;gap:10px;padding:5px 12px;border-radius:99px;background:rgba(255,255,255,.12)}

/* ---------- window shell ---------- */
.win{border-radius:var(--wr,6px);overflow:hidden;background:var(--win);color:var(--fg);box-shadow:var(--wsh,0 8px 26px rgba(0,0,0,.28),0 0 0 1px rgba(0,0,0,.18));
  font-family:var(--font);font-size:var(--fs,13.33px);line-height:1.38}
.f-noto{--font:'P12 Noto',sans-serif}
.f-inter{--font:'P12 Inter',sans-serif;--fs:14px}
.tb{display:flex;align-items:center;gap:8px;padding:0 6px 0 10px;position:relative}
.tb-t{font-weight:400}
.tb-btns{display:flex;gap:6px;align-items:center;margin-left:auto}
/* KWin Breeze (Plasma 6): header colour, centred title, chevrons + ✕ */
.tb-kwin{height:30px;background:var(--hdr);color:var(--fg)}
.tb-kwin .tb-t{position:absolute;left:34px;right:84px;text-align:center;pointer-events:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kb{width:20px;height:20px;display:grid;place-items:center;border-radius:50%}
.kb .i{width:14px;height:14px}
.kb-x{background:transparent}
/* GTK 3 CSD (Adwaita 3.24) */
.tb-gtk3{height:38px;background:linear-gradient(#ededed,#e6e4e2);border-bottom:1px solid #c0bdb9;color:#2e3436}
.tb-gtk3 .tb-t,.tb-qtadw .tb-t{position:absolute;left:0;right:0;text-align:center;font-weight:700}
.gb{width:26px;height:26px;display:grid;place-items:center;border-radius:5px}
body.dark .tb-gtk3{background:linear-gradient(#303030,#2b2b2b);border-color:#1b1b1b;color:#eeeeec}
/* libadwaita header bar / Qt's Adwaita decoration */
.tb-adw{height:47px;background:var(--hbg);padding:0 6px;box-shadow:inset 0 -1px var(--hbline)}
.tb-adw .tb-tt{position:absolute;left:0;right:0;text-align:center;pointer-events:none;display:flex;flex-direction:column;line-height:1.2}
.tb-adw .tb-t{font-weight:700}
.tb-adw .tb-s{font-size:.86em;opacity:.55}
.hb-l,.hb-r{display:flex;gap:4px;align-items:center}.hb-r{margin-left:auto}
.ab{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;background:var(--abg,rgba(0,0,6,.1))}
.ab .i{width:13px;height:13px}
.tb-qtadw{height:38px;background:#ebebeb;color:#2e2e32;border-bottom:1px solid #d6d6d6}
body.dark .tb-qtadw{background:#303030;color:#fff;border-color:#1f1f1f}
body.dark .tb-qtadw .ab{--abg:rgba(255,255,255,.12)}

/* ---------- shared bits, coloured per skin ---------- */
.btn{display:inline-flex;align-items:center;gap:6px;height:var(--bh,30px);padding:0 10px;border-radius:var(--br,5px);background:var(--btn);border:1px solid var(--btnline);color:var(--fg);white-space:nowrap;font-weight:var(--bw,400)}
.btn.icon{padding:0;width:var(--bh,30px);justify-content:center}
.btn.sm{--bh:26px;padding:0 8px;font-size:.93em}
.btn.combo{justify-content:space-between;min-width:118px}
.btn.destructive{color:var(--bad)}
.btn.hide{display:none}
.field{display:inline-flex;align-items:center;gap:6px;height:var(--bh,30px);padding:0 8px;border-radius:var(--br,5px);background:var(--view);border:1px solid var(--btnline);color:var(--dim);min-width:170px}
.filters{display:flex;gap:8px;align-items:center;margin-bottom:10px}
.sect{font-weight:700;margin:12px 2px 6px}
.sect:first-of-type{margin-top:2px}
.list{background:var(--view);border:1px solid var(--line);border-radius:var(--lr,8px);overflow:hidden}
.rw{border-top:1px solid var(--line);padding:9px 12px}
.rw:first-child{border-top:0}
.rw-h{display:flex;gap:12px;align-items:flex-start}
.rw-main{flex:1;min-width:0}
.tx{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.tx.rtl{text-align:right;font-size:1.06em}
.tx.none{font-style:italic;color:var(--dim)}
.meta{color:var(--dim);font-size:.9em;margin-top:2px}
.time{font-variant-numeric:tabular-nums}
.st{display:inline-flex;align-items:center;gap:3px;font-weight:600}
.st b{font-weight:600}.st .i{width:13px;height:13px}
.st-ok{color:var(--ok)}.st-warn{color:var(--warn)}.st-bad{color:var(--bad)}
.why{color:var(--dim)}
.rw-act{display:flex;gap:6px;align-items:center}
.rw.is-open{background:var(--openbg,transparent)}
.rw-open{margin-top:10px;padding-top:8px;border-top:1px dashed var(--line);display:flex;flex-direction:column;gap:7px}
.kv{display:grid;grid-template-columns:92px 1fr;gap:10px;align-items:start}
.kv .k{color:var(--dim);font-size:.92em;padding-top:2px}
.kv .v{display:flex;gap:10px;align-items:flex-start;justify-content:space-between}
.tag{font-size:.78em;font-weight:700;color:var(--ok);border:1px solid currentColor;border-radius:4px;padding:0 4px;margin-left:4px}
.dim{color:var(--dim)}.it{font-style:italic}
.steps{list-style:none;display:flex;flex-direction:column;gap:2px}
.steps li{display:flex;gap:6px;align-items:center}.steps li b{font-weight:600;color:var(--fg)}
.steps .i{width:14px;height:14px}
.steps li.st-ok .i{color:var(--ok)}.steps li.st-warn .i{color:var(--warn)}
.bar{display:flex;gap:8px;align-items:center;margin-top:2px}
.row{display:flex;align-items:center;gap:10px;padding:8px 12px;border-top:1px solid var(--line);min-height:44px}
.row:first-child{border-top:0}
.rt{flex:1;display:flex;flex-direction:column}.rt b{font-weight:400}.rt span{font-size:.88em;color:var(--dim)}
.kbd{font-family:inherit;font-size:.9em;padding:2px 8px;border-radius:5px;border:1px solid var(--btnline);background:var(--btn);box-shadow:inset 0 -1px var(--btnline)}
.sw{width:var(--sww,40px);height:var(--swh,22px);border-radius:99px;background:var(--swoff);position:relative;display:inline-block;flex:none}
.sw i{position:absolute;top:2px;left:2px;width:calc(var(--swh,22px) - 4px);height:calc(var(--swh,22px) - 4px);border-radius:50%;background:#fff;box-shadow:0 1px 2px rgba(0,0,0,.3)}
.sw.on{background:var(--acc)}.sw.on i{left:auto;right:2px}
.foot{display:flex;gap:8px;padding:10px 12px;border-top:1px solid var(--line)}
.hint{color:var(--dim);font-size:.88em;margin:8px 4px 0}
.bubs{padding:12px 14px;display:flex;flex-direction:column;gap:10px;background:var(--view)}
.bub{max-width:86%;display:flex;flex-direction:column}
.bub.r{align-self:flex-end;align-items:flex-end}
.who{font-size:.85em;font-weight:600;margin:0 4px 2px}
.bb{padding:7px 11px;border-radius:var(--bubr,12px);background:var(--b1);color:var(--fg)}
.bub.s2 .bb{background:var(--b2)}
.bub.me .bb{background:var(--bme);color:var(--bmefg)}
.bb[dir=rtl]{text-align:right;font-size:1.05em}

/* ---------- GTK 3 layout (both skins) ---------- */
.g3-body{padding:12px}
.g3-set{display:flex;gap:12px;padding:12px 12px 4px}
.g3side{width:128px;flex:none;background:var(--view);border:1px solid var(--line);border-radius:6px;padding:5px 0;display:flex;flex-direction:column}
.g3side a{padding:5px 9px;margin:1px 6px;border-radius:6px;font-size:.95em}
.g3side a.on{background:var(--sel);color:var(--selfg)}
.g3c{flex:1;min-width:0}
.tk-gtk3 .rw{padding:8px 12px}
.btn.suggested{background:var(--sug);color:var(--sugfg);border-color:var(--sugline)}

/* ---------- skin: Breeze-GTK on KDE (Plasma 6 colours) + today's app CSS ---------- */
.s-breezegtk{--win:#eff0f1;--view:#ffffff;--hdr:#dee0e2;--fg:#232629;--dim:#5f6870;--line:rgba(35,38,41,.16);
  --btn:linear-gradient(#fdfdfd,#f4f5f5);--btnline:#babdc0;--br:5px;--acc:#2a8ac2;--sel:#3daee9;--selfg:#fff;--swoff:#8c9298;
  --ok:#1d7a3c;--warn:#a25a00;--bad:#b3261e;--sug:#3daee9;--sugfg:#fff;--sugline:#2c9fd8;--lr:10px;
  --b1:#eef0f2;--b2:#f4ece1;--bme:#d4ebf8;--bmefg:#1b1e20;--openbg:rgba(61,174,233,.06)}
body.dark .s-breezegtk{--win:#202326;--view:#141618;--hdr:#2a2e32;--fg:#fcfcfc;--dim:#a8b0b8;--line:rgba(252,252,252,.14);
  --btn:linear-gradient(#31363b,#2b2f33);--btnline:#4c5257;--swoff:#5c6369;--acc:#3a8fc4;--ok:#5fd38d;--warn:#f5b356;--bad:#ff7b72;
  --b1:#262a2e;--b2:#2f2a24;--bme:#1c3a50;--bmefg:#fcfcfc;--openbg:rgba(61,174,233,.08)}
/* ---------- skin: Adwaita GTK 3 (legacy) on GNOME ---------- */
.s-adwgtk3{--win:#f6f5f4;--view:#ffffff;--fg:#2e3436;--dim:#5e6466;--line:#d8d4d0;--btn:linear-gradient(#f6f5f4,#edebe9);--btnline:#cdc7c2;
  --br:5px;--bh:32px;--acc:#3584e4;--sel:#3584e4;--selfg:#fff;--swoff:#e1dedb;--ok:#1d7a3c;--warn:#a25a00;--bad:#b3261e;
  --sug:linear-gradient(#3787e5,#2f80df);--sugfg:#fff;--sugline:#1b6acb;--lr:10px;--wsh:0 10px 28px rgba(0,0,0,.32),0 0 0 1px rgba(0,0,0,.2);--wr:8px 8px 0 0;
  --b1:#f1efed;--b2:#f6eee4;--bme:#d7e6fa;--bmefg:#1c1f21;--openbg:rgba(53,132,228,.05)}
body.dark .s-adwgtk3{--win:#353535;--view:#2d2d2d;--fg:#eeeeec;--dim:#b4b6b2;--line:#1b1b1b;--btn:linear-gradient(#3a3a3a,#353535);--btnline:#1b1b1b;
  --swoff:#282828;--ok:#5fd38d;--warn:#f5b356;--bad:#ff7b72;--sug:linear-gradient(#2a76d0,#1f6bc6);--sugline:#0f3b71;
  --b1:#3a3a3a;--b2:#3f3a33;--bme:#1f4a7a;--bmefg:#fff;--openbg:rgba(53,132,228,.08)}
.s-adwgtk3 .btn{box-shadow:inset 0 1px rgba(255,255,255,.8)}
body.dark .s-adwgtk3 .btn{box-shadow:inset 0 1px rgba(255,255,255,.04)}
.s-adwgtk3 .sw{border:1px solid #cdc7c2}body.dark .s-adwgtk3 .sw{border-color:#1b1b1b}
.s-adwgtk3 .g3side{border-radius:0;border-color:var(--line)}
.s-adwgtk3 .g3side a{border-radius:0;margin:0}

/* ---------- skin: libadwaita 1.6 (same on both desktops) ---------- */
.s-adw{--win:#fafafb;--view:#ffffff;--hbg:#ffffff;--hbline:rgba(0,0,6,.07);--fg:rgba(0,0,6,.8);--dim:rgba(0,0,6,.6);--line:rgba(0,0,6,.07);
  --btn:rgba(0,0,6,.08);--btnline:transparent;--br:6px;--bh:34px;--bw:700;--acc:#3584e4;--ok:#1b8553;--warn:#9c6e03;--bad:#c30000;
  --swoff:rgba(0,0,6,.2);--lr:12px;--wr:12px;--sww:46px;--swh:26px;--wsh:0 12px 30px rgba(0,0,0,.3),0 0 0 1px rgba(0,0,6,.1);
  --b1:#f0f0f2;--b2:#f7f0e6;--bme:#3584e4;--bmefg:#fff;--bubr:14px}
body.dark .s-adw{--win:#222226;--view:#36363a;--hbg:#2e2e32;--hbline:rgba(0,0,0,.36);--fg:#ffffff;--dim:rgba(255,255,255,.62);--line:rgba(0,0,0,.36);
  --btn:rgba(255,255,255,.1);--ok:#78e9ab;--warn:#ffc252;--bad:#ff938c;--swoff:rgba(255,255,255,.2);--abg:rgba(255,255,255,.1);
  --b1:#3a3a3e;--b2:#40392f;--bme:#3584e4;--bmefg:#fff}
.s-adw .list{border:0;box-shadow:0 0 0 1px rgba(0,0,6,.03),0 1px 3px 1px rgba(0,0,6,.07),0 2px 6px 2px rgba(0,0,6,.03)}
body.dark .s-adw .list{box-shadow:0 0 0 1px rgba(0,0,6,.09),0 1px 3px 1px rgba(0,0,6,.2)}
.s-adw .btn.flat{background:transparent}
.s-adw .btn.destructive-text{color:var(--bad)}
.s-adw .btn.destructive{background:rgba(224,27,36,.1);color:var(--bad)}
.s-adw .adw-body{padding:12px 18px 16px}
.s-adw .clamp{max-width:760px;margin:0 auto}
.s-adw .sect{font-weight:700;margin:14px 6px 8px}
.s-adw .rw{padding:12px 14px}
.s-adw .rw-open{border-top:1px solid var(--line);margin:12px -14px 0;padding:12px 14px 2px}
.s-adw .chev .i{transition:none;opacity:.7}.s-adw .chev.open .i{transform:rotate(90deg)}
.s-adw .chev{width:24px;display:grid;place-items:center}
.s-adw .meta .st{font-weight:700}
.s-adw .row{min-height:52px;padding:8px 14px}
.s-adw .row .dim+.i{opacity:.7}
.s-adw .kbd{border:0;background:var(--btn);box-shadow:none;font-weight:700}
.s-adw.d-gnome .bubs,.s-adw .bubs{background:var(--win)}
.s-adw .tb-adw .btn.icon{--bh:34px}

/* ---------- skin: Kirigami on Breeze (Plasma 6) ---------- */
.s-kiri{--win:#eff0f1;--view:#ffffff;--hdr:#dee0e2;--fg:#232629;--dim:#707d8a;--line:rgba(35,38,41,.15);
  --btn:#fcfcfc;--btnline:#bdc0c3;--br:5px;--acc:#3daee9;--ok:#27ae60;--warn:#f67400;--bad:#da4453;--swoff:#babdc0;
  --hl:rgba(61,174,233,.22);--hlline:#3daee9;--lr:6px;--b1:#eff0f1;--b2:#f6eadc;--bme:#c6e7f8;--bmefg:#232629;--bubr:6px}
body.dark .s-kiri{--win:#202326;--view:#141618;--hdr:#2a2e32;--fg:#fcfcfc;--dim:#a1a9b1;--line:rgba(252,252,252,.13);
  --btn:#292c30;--btnline:#4d5156;--swoff:#4d5156;--hl:rgba(61,174,233,.28);--b1:#292c30;--b2:#33291f;--bme:#1d4a63;--bmefg:#fcfcfc}
/* ---------- skin: Kirigami on GNOME, Fusion fallback ---------- */
.s-fusion{--win:#efefef;--view:#ffffff;--fg:#000000;--dim:#5b5b5b;--line:#c8c8c8;--btn:linear-gradient(#fbfbfb,#ececec);--btnline:#a8a8a8;--br:2px;
  --acc:#308cc6;--ok:#27ae60;--warn:#f67400;--bad:#da4453;--swoff:#b3b3b3;--hl:#308cc6;--hlline:#2a7ab0;--hlfg:#fff;--lr:2px;
  --b1:#e9e9e9;--b2:#f1e8dc;--bme:#cfe3f2;--bmefg:#000;--bubr:6px;--wr:12px 12px 0 0}
body.dark .s-fusion{--win:#323232;--view:#262626;--fg:#ffffff;--dim:#b0b0b0;--line:#4a4a4a;--btn:linear-gradient(#444,#3a3a3a);--btnline:#1f1f1f;
  --swoff:#5a5a5a;--hl:#2f65ca;--hlline:#2f65ca;--b1:#3a3a3a;--b2:#3d362c;--bme:#21486b;--bmefg:#fff}
/* Kirigami layout (both) */
.kbody{display:flex;min-height:0}
.kside{width:168px;flex:none;background:var(--win);border-right:1px solid var(--line);padding:8px 6px;display:flex;flex-direction:column;gap:2px}
.kside a{display:flex;gap:8px;align-items:center;padding:6px 8px;border-radius:var(--br);border:1px solid transparent}
.kside a.on{background:var(--hl);border-color:var(--hlline);color:var(--hlfg,var(--fg))}
.ksearch{display:flex;gap:6px;align-items:center;height:30px;padding:0 8px;border:1px solid var(--btnline);border-radius:var(--br);background:var(--view);color:var(--dim);margin-bottom:6px}
.kpage{flex:1;min-width:0;background:var(--view);padding:0 0 10px}
.kpage-h{display:flex;align-items:center;gap:8px;height:46px;padding:0 10px 0 14px;background:var(--win);border-bottom:1px solid var(--line)}
.kpage-h h4{font-size:1.25em;font-weight:400}
.kpage-h.sm{height:40px}
.kpage .filters{padding:10px 14px 0;margin-bottom:4px}
.tk-kiri .sect{margin:8px 14px 0;padding-bottom:4px;border-bottom:1px solid var(--line);font-weight:600}
.tk-kiri .list{border:0;border-radius:0;background:transparent}
.tk-kiri .rw{padding:9px 14px}
.tk-kiri .rw.is-open{background:var(--hl);--openbg:var(--hl);box-shadow:inset 0 0 0 1px var(--hlline)}
.s-fusion.tk-kiri .rw.is-open{background:rgba(48,140,198,.10);box-shadow:inset 3px 0 0 var(--acc)}
body.dark .s-fusion.tk-kiri .rw.is-open{background:rgba(47,101,202,.18)}
.btn.tool{background:transparent;border-color:transparent}
.btn.default{border-color:var(--acc);box-shadow:inset 0 0 0 1px var(--acc)}
.s-fusion .btn.default{border-color:#2a7ab0;box-shadow:none}
.kset{background:var(--win)}
.form{display:grid;grid-template-columns:auto 1fr;gap:10px 10px;align-items:center;padding:14px 16px}
.form label{text-align:right}
.form>div{display:flex;gap:8px;align-items:center}
.tk-kiri .bubs{background:var(--view)}
.s-kiri .sw{--sww:36px;--swh:18px;border:1px solid var(--acc)}
.s-fusion .sw{border-radius:3px;--sww:38px;--swh:18px;background:var(--view);border:1px solid var(--btnline)}
.s-fusion .sw.on{background:var(--acc);border-color:#2a7ab0}
.s-fusion .sw i{border-radius:2px;background:linear-gradient(#fdfdfd,#e6e6e6);top:1px;width:14px;height:14px;box-shadow:0 0 0 1px #8a8a8a}
.s-fusion .sw.on i{right:1px}
"""

SHOW_JS = """
const q=new URLSearchParams(location.search);
if(q.has('dark'))document.body.classList.add('dark');
const d=q.get('desk')||'all';
if(d!=='all')document.querySelectorAll('.desk').forEach(x=>{if(x.id!=='desk-'+d)x.remove()});
"""

page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>P12 exploration · illustrative — native Linux toolkits compared</title>
<style>{FONTS}{CSS}</style></head><body>
<div class="top"><span class="badge">P12 exploration · illustrative</span><h1>Whisper Dictate as a native Linux app: three toolkits on two desktops</h1></div>
<div class="top"><p>Same screen everywhere: Dictation history (one take opened, one Arabic take), a small Settings window, a transcript in chat bubbles (#78-1 C). Hand-drawn approximations of each toolkit’s default look. All takes, apps, names and times are [sample]. Not a design-review decision.</p></div>
{desk_row('kde')}{desk_row('gnome')}
<p class="foot-note">Colours: Breeze (Plasma 6), Breeze-GTK, Adwaita GTK 3.24, libadwaita 1.6, Qt 6.8 Fusion. Fonts: Noto Sans on KDE (bundled subset), Inter standing in for GNOME 48’s Adwaita Sans (GNOME 47 uses Cantarell), Noto Sans Arabic for the RTL lines. Status words keep an icon so colour is never the only signal. GTK 3 status colours are today’s app overrides; Kirigami shows Breeze’s stock positive/neutral text colours, which are about 3:1 on white. P12 exploration · illustrative.</p>
<script>{SHOW_JS}</script></body></html>"""

open(OUT, "w", encoding="utf-8").write(page)
print(OUT, len(page))
