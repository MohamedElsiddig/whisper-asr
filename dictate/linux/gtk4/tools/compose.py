#!/usr/bin/env python3
"""Compose the review sheets from the raw shots (Pillow, in the test image):

    p12-built-<surface>-<theme>.png      CURRENT (GTK 3, real render) | NEW (GTK 4, built) — 2560×1440 viewport at 2×
    p12-approved-vs-built-<surface>-<theme>.png   the approved mockup's NEW column | the built window (same surface)

    python3 -I compose.py <raw-dir> <mockup-dir-or-''> <out-dir>
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

RAW, MOCK, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
W, H = 5120, 2880                    # 2560 × 1440 at 2×
PAD = 64
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
THEMES = {"light": {"bg": (236, 236, 238), "panel": (250, 250, 251), "ink": (30, 30, 34), "dim": (96, 96, 104),
                    "cur": (220, 220, 224), "new": (214, 228, 250)},
          "dark": {"bg": (24, 24, 27), "panel": (36, 36, 40), "ink": (236, 236, 240), "dim": (160, 160, 168),
                   "cur": (60, 60, 66), "new": (36, 58, 96)}}

SURFACES = [
    ("settings-connection", "3 · Settings — Connection", "settings-connection", "Connection page",
     "AdwPreferencesPage · Connection (instant apply, keyring, Pair with a code, certificate row)"),
    ("settings-shortcuts", "3 · Settings — Shortcuts", "settings-shortcuts", "Shortcuts page",
     "AdwPreferencesPage · Shortcuts (mode radios, key caps, single key)"),
    ("settings-language", "4 · Settings — Language & Model", "settings-language", "Language & Model page",
     "AdwPreferencesPage · Language & Model (AdwComboRow, searchable target)"),
    ("settings-cleanup", "4 · Settings — Clean Up", "settings-cleanup", "Clean up page",
     "AdwPreferencesPage · Clean Up (AdwToggleGroup, AdwSpinRow)"),
    ("settings-recording", "5 · Settings — Recording", "settings-recording", "Recording page",
     "AdwPreferencesPage · Recording"),
    ("settings-paste", "5 · Settings — Paste", "settings-paste", "Paste page", "AdwPreferencesPage · Paste"),
    ("settings-access", "5 · Settings — Access", "settings-access", "Access page", "AdwPreferencesPage · Access"),
    ("history", "6 · Dictation history (#72 on Linux)", None, "last take only, in memory — no window",
     "History page · one take opened in place · Arabic RTL row · failed take with Retry"),
    ("welcome", "8 · First run and pairing (#77 on Linux)", "settings-connection", "first run = Connection page + Apply",
     "Welcome · Step 1 Connect → Trust This Server? → Paired + Step 2"),
]
APPROVED = {"settings-connection": "mini-gtk4-settings-connection-shortcuts", "settings-shortcuts":
            "mini-gtk4-settings-connection-shortcuts", "settings-language": "mini-gtk4-settings-language-cleanup",
            "settings-cleanup": "mini-gtk4-settings-language-cleanup", "settings-recording":
            "mini-gtk4-settings-recording-paste-access", "settings-paste": "mini-gtk4-settings-recording-paste-access",
            "settings-access": "mini-gtk4-settings-recording-paste-access", "history": "mini-gtk4-history",
            "welcome": "mini-gtk4-pairing", "pill": "mini-gtk4-pill", "assistant-edit": "mini-gtk4-assistant-edit"}
# P8.2 part 2: the pill states (approved vs built only — the GTK 3 pill is not rendered here). The pill mockup's lower
# part is the GNOME panel (not built: KDE only), so only its top is the NEW column.
PILLS = [("pill", "2 · Recording pill (P8.2 part 2)",
          ["listening", "preview", "transcribing", "done", "error", "preview-ar"]),
         ("assistant-edit", "7 · Edit by voice and Assistant (P8.2 part 2)",
          ["edit-listening", "edit-replaced", "thinking", "answer"])]
MOCK_HEIGHT = {"pill": 0.53, "assistant-edit": 0.9}


def font(size, bold=False):
    return ImageFont.truetype(BOLD if bold else FONT, size)


def fit(image, box_w, box_h, grow=1.0):
    scale = min(box_w / image.width, box_h / image.height, grow)
    return image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))), Image.LANCZOS)


def tag(draw, x, y, text, fill, ink):
    f = font(30, True)
    w = draw.textlength(text, font=f)
    draw.rounded_rectangle((x, y, x + w + 28, y + 50), 10, fill=fill)
    draw.text((x + 14, y + 8), text, font=f, fill=ink)
    return x + w + 44


def panel(sheet, draw, box, label_tag, label, image, colors, fill, grow=1.0):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, 24, fill=colors["panel"])
    nx = tag(draw, x0 + 32, y0 + 28, label_tag, fill, colors["ink"])
    draw.text((nx, y0 + 34), label, font=font(30), fill=colors["ink"])
    inner = (x0 + 40, y0 + 110, x1 - 40, y1 - 40)
    if image is None:
        draw.text((inner[0] + 20, inner[1] + 20), "No window: the GTK 3 app keeps only the last take in memory;\n"
                  "every older take is in the console's Dictation page.", font=font(36), fill=colors["dim"])
        return
    shot = fit(image, inner[2] - inner[0], inner[3] - inner[1], grow)
    sheet.paste(shot, (inner[0] + (inner[2] - inner[0] - shot.width) // 2, inner[1]), shot if shot.mode == "RGBA"
                else None)


def load(name):
    path = os.path.join(RAW, name)
    return Image.open(path).convert("RGBA") if os.path.exists(path) else None


def stack(images, gap=40):
    images = [i for i in images if i is not None]
    width = max(i.width for i in images)
    height = sum(i.height for i in images) + gap * (len(images) - 1)
    out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    y = 0
    for i in images:
        out.paste(i, ((width - i.width) // 2, y), i)
        y += i.height + gap
    return out


def side_by_side(images, gap=40):
    images = [i for i in images if i is not None]
    height = max(i.height for i in images)
    out = Image.new("RGBA", (sum(i.width for i in images) + gap * (len(images) - 1), height), (0, 0, 0, 0))
    x = 0
    for i in images:
        out.paste(i, (x, 0), i)
        x += i.width + gap
    return out


def pill_grid(names, theme):
    """The pill shots, labelled, on the mockup's wallpaper gradient (the .osd pill reads on any wallpaper)."""
    shots = [(n, load(f"pill-{n}-{theme}.png")) for n in names]
    shots = [(n, i) for n, i in shots if i is not None]
    col_w = max(i.width for _n, i in shots) + 80
    row_h = max(i.height for _n, i in shots) + 110
    cols = 2
    rows = (len(shots) + cols - 1) // cols
    out = Image.new("RGBA", (cols * col_w + 80, rows * row_h + 60))
    draw = ImageDraw.Draw(out)
    top, bottom = ((164, 184, 222), (228, 196, 190)) if theme == "light" else ((28, 34, 60), (64, 40, 62))
    for y in range(out.height):
        t = y / max(1, out.height - 1)
        draw.line([(0, y), (out.width, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    for index, (name, image) in enumerate(shots):
        x, y = 60 + (index % cols) * col_w, 40 + (index // cols) * row_h
        draw.text((x, y), name.upper().replace("-", " "), font=font(34, True), fill=THEMES[theme]["ink"])
        out.paste(image, (x, y + 60), image)
    return out


def new_image(key, theme):
    for pill_key, _title, names in PILLS:
        if key == pill_key:
            return pill_grid(names, theme)
    if key == "welcome":
        return side_by_side([load(f"welcome-{theme}.png"), stack([load(f"welcome-trust-{theme}.png"),
                                                                  load(f"welcome-paired-{theme}.png")])])
    if key == "history":
        return side_by_side([load(f"history-{theme}.png"), stack([load(f"history-empty-{theme}.png"),
                                                                  load(f"history-narrow-{theme}.png")])])
    if key == "settings-connection":
        return side_by_side([load(f"settings-connection-{theme}.png"),
                             load(f"settings-connection-paired-{theme}.png")])
    if key == "settings-cleanup":
        return side_by_side([load(f"settings-cleanup-{theme}.png"), load(f"settings-cleanup-key-{theme}.png")])
    return load(f"{key}-{theme}.png")


def sheet(key, title, current_key, current_label, new_label, theme):
    colors = THEMES[theme]
    out = Image.new("RGB", (W, H), colors["bg"])
    draw = ImageDraw.Draw(out)
    draw.text((PAD, 40), title, font=font(52, True), fill=colors["ink"])
    tx = PAD + draw.textlength(title, font=font(52, True)) + 30
    tag(draw, tx, 46, "P12 · built (part 1)", (250, 222, 180) if theme == "light" else (110, 80, 30), colors["ink"])
    draw.text((W - PAD - 1500, 54), "[sample] host, models, keys and dictations · rendered in Docker",
              font=font(28), fill=colors["dim"])
    split = int(W * 0.40)
    current = load(f"gtk3-{current_key}-{theme}.png") if current_key else None
    panel(out, draw, (PAD, 140, split - 20, H - PAD), "CURRENT", f"GTK 3 · {current_label}", current, colors,
          colors["cur"])
    panel(out, draw, (split + 20, 140, W - PAD, H - PAD), "NEW · GTK 4", new_label, new_image(key, theme), colors,
          colors["new"])
    out.save(os.path.join(OUT, f"p12-built-{key}-{theme}.png"))
    print(f"p12-built-{key}-{theme}.png")


def approved(key, title, theme):
    path = os.path.join(MOCK, f"{APPROVED[key]}-{theme}.png") if MOCK else ""
    if not path or not os.path.exists(path):
        return
    colors = THEMES[theme]
    mock = Image.open(path).convert("RGBA")
    mock = mock.crop((mock.width // 2, 0, mock.width, int(mock.height * MOCK_HEIGHT.get(key, 1.0))))  # NEW column
    out = Image.new("RGB", (W, H), colors["bg"])
    draw = ImageDraw.Draw(out)
    draw.text((PAD, 40), f"{title} — approved mockup vs built", font=font(52, True), fill=colors["ink"])
    split = W // 2
    panel(out, draw, (PAD, 140, split - 20, H - PAD), "APPROVED", f"{APPROVED[key]} (NEW column)", mock, colors,
          colors["cur"])
    panel(out, draw, (split + 20, 140, W - PAD, H - PAD), "BUILT", "GTK 4 + libadwaita, rendered in Docker",
          new_image(key, theme), colors, colors["new"], grow=2.0 if key in MOCK_HEIGHT else 1.0)
    out.save(os.path.join(OUT, f"p12-approved-vs-built-{key}-{theme}.png"))
    print(f"p12-approved-vs-built-{key}-{theme}.png")


os.makedirs(OUT, exist_ok=True)
for theme in ("light", "dark"):
    for key, title, current_key, current_label, new_label in SURFACES:
        sheet(key, title, current_key, current_label, new_label, theme)
        approved(key, title, theme)
    for key, title, _names in PILLS:
        approved(key, title, theme)
