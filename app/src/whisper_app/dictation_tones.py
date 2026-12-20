"""P8.1 item 2: tone per app (docs/API-CONTRACT.md "P8.1 — Tone per app", plan docs/plans/P8.1-PLAN.md "Item 2").

A dictation client sends `style: "auto"` with the frontmost app; the server picks the clean-up tone here. This module
is pure data plus the settings row: the built-in app catalogue, the settings shape and its validation, the stored
`dictation_tone` setting, `resolve()`, and the "apps seen" query. The route is `dictation_tones_api.py`; the prompts,
the rule-based `plain` tone and the guards are in `dictation_cleanup.py`.

Nothing here logs an app id, a site or a text.
"""
import logging
import re
from datetime import datetime, timedelta, timezone


log = logging.getLogger(__name__)
SETTING = "dictation_tone"
TONES = ("light", "standard", "formal", "casual", "plain", "off")
MODEL_TONES = ("light", "standard", "formal", "casual")        # the tones that call the text model
CATEGORIES = ("email", "chat", "code", "browser")
DEFAULT_CATEGORIES = {"email": "formal", "chat": "casual", "code": "plain", "browser": "default"}
DEFAULT_TONE = "light"
MAX_RULES, MAX_MATCH, MAX_NAME = 200, 200, 120
SITE_RE = re.compile(r"^[a-z0-9-]{1,32}$")
SEEN_DAYS, SEEN_LIMIT = 90, 50
MAX_CATEGORY = 80
CATEGORY_RE = re.compile(r"[^a-z0-9;._ -]")
# declared app category (Mac LSApplicationCategoryType, Linux .desktop Categories) -> built-in category
DECLARED = {"developer-tools": "code", "development": "code", "social-networking": "chat", "chat": "chat",
            "instantmessaging": "chat", "email": "email"}

# the sites the Mac matches from a browser window title (dictate/testdata/tones.json `sites`); only the key is sent
BUILTIN_SITES = {
    "gmail": ("Gmail", "email"), "outlook": ("Outlook", "email"),
    "slack": ("Slack", "chat"), "whatsapp": ("WhatsApp", "chat"), "teams": ("Teams", "chat"),
    "discord": ("Discord", "chat"),
}


def _apps(category: str, platform: str, entries, prefix: bool = False) -> list[dict]:
    return [{"id": i, "name": n, "category": category, "platform": platform, "prefix": prefix} for i, n in entries]


# Built-in catalogue (macOS bundle ids; Linux ids are desktop-file / WM-class names). Matching is case-insensitive.
# Ids marked "verified" were read from an installed app on the build machine (10 Nov); the rest are the vendors'
# published ids and the owner's "apps seen" list covers any that differ.
BUILTIN_APPS: list[dict] = [
    *_apps("email", "mac", [("com.apple.mail", "Mail"), ("com.microsoft.Outlook", "Outlook"),
                            ("com.readdle.smartemail-Mac", "Spark"),
                            ("com.readdle.SparkDesktop.appstore", "Spark"), ("org.mozilla.thunderbird", "Thunderbird")]),
    *_apps("email", "linux", [("org.mozilla.thunderbird", "Thunderbird"), ("thunderbird", "Thunderbird"),
                              ("org.kde.kmail2", "KMail"), ("org.gnome.Evolution", "Evolution")]),
    *_apps("chat", "mac", [("com.tinyspeck.slackmacgap", "Slack"), ("com.apple.MobileSMS", "Messages"),
                           ("net.whatsapp.WhatsApp", "WhatsApp"), ("com.microsoft.teams2", "Teams"),
                           ("com.microsoft.teams", "Teams (classic)"), ("ru.keepcoder.Telegram", "Telegram"),
                           ("com.hnc.Discord", "Discord"), ("org.whispersystems.signal-desktop", "Signal")]),
    *_apps("chat", "linux", [("slack", "Slack"), ("com.slack.Slack", "Slack"), ("org.telegram.desktop", "Telegram"),
                             ("discord", "Discord"), ("signal", "Signal")]),
    *_apps("code", "mac", [("com.apple.dt.Xcode", "Xcode"), ("com.microsoft.VSCode", "VS Code"),
                           ("com.microsoft.VSCodeInsiders", "VS Code Insiders"),
                           ("com.todesktop.230313mzl4w4u92", "Cursor"), ("dev.zed.Zed", "Zed"),
                           ("com.sublimetext.4", "Sublime Text"), ("com.apple.Terminal", "Terminal"),
                           ("com.googlecode.iterm2", "iTerm"), ("dev.warp.Warp-Stable", "Warp"),
                           ("com.mitchellh.ghostty", "Ghostty"), ("net.kovidgoyal.kitty", "kitty"),
                           ("org.alacritty", "Alacritty")]),
    *_apps("code", "mac", [("com.jetbrains.", "JetBrains IDEs")], prefix=True),
    *_apps("code", "linux", [("code", "VS Code"), ("org.kde.kate", "Kate"), ("org.kde.konsole", "Konsole"),
                             ("org.gnome.Terminal", "GNOME Terminal"), ("kitty", "kitty"),
                             ("Alacritty", "Alacritty")]),
    *_apps("code", "linux", [("jetbrains-", "JetBrains IDEs")], prefix=True),
    *_apps("browser", "mac", [("com.apple.Safari", "Safari"), ("com.google.Chrome", "Chrome"),
                              ("org.mozilla.firefox", "Firefox"), ("company.thebrowser.Browser", "Arc"),
                              ("com.microsoft.edgemac", "Edge"), ("com.brave.Browser", "Brave")]),
    *_apps("browser", "linux", [("firefox", "Firefox"), ("org.mozilla.firefox", "Firefox"),
                                ("google-chrome", "Chrome"), ("chromium", "Chromium"),
                                ("brave-browser", "Brave")]),
]
_EXACT = {a["id"].casefold(): a["category"] for a in BUILTIN_APPS if not a["prefix"]}
_PREFIX = [(a["id"].casefold(), a["category"]) for a in BUILTIN_APPS if a["prefix"]]


def normalize_category(raw) -> str | None:
    """A declared category as stored: trimmed, lower-case, only [a-z0-9;._ -], at most 80 characters; None when
    empty or not text. Never raises."""
    if not isinstance(raw, str):
        return None
    out = CATEGORY_RE.sub("", raw.strip().lower())[:MAX_CATEGORY].strip()
    return out or None


def declared_category(category: str | None) -> tuple[str, str] | None:
    """(built-in category, the declared name matched) for a normalised declared category, else None. Mac gives one
    `public.app-category.<name>`; Linux gives `A;B;C;` (the first known token wins)."""
    cat = normalize_category(category)
    if not cat:
        return None
    for token in cat.split(";"):
        token = token.strip().removeprefix("public.app-category.")
        if token in DECLARED:
            return DECLARED[token], token
    return None


class ToneError(Exception):
    """A refused settings value (the route answers 422 `bad_request`)."""


# ---------------------------------------------------------------- settings
def defaults() -> dict:
    return {"default": DEFAULT_TONE, "categories": dict(DEFAULT_CATEGORIES), "rules": []}


def builtin_category(app_id: str | None) -> str | None:
    if not app_id:
        return None
    key = app_id.strip().casefold()
    if key in _EXACT:
        return _EXACT[key]
    return next((cat for prefix, cat in _PREFIX if key.startswith(prefix)), None)


def validate(raw) -> dict:
    """The settings from a PUT body (a full replace; unknown fields refused). Raises ToneError with the reason."""
    if not isinstance(raw, dict):
        raise ToneError("the body must be a JSON object")
    extra = set(raw) - {"default", "categories", "rules"}
    if extra:
        raise ToneError(f"unknown field: {sorted(extra)[0]}")
    default = raw.get("default", DEFAULT_TONE)
    if default not in TONES or default == "off":
        raise ToneError('default must be one of light, standard, formal, casual, plain ("off" is for a rule)')
    cats = raw.get("categories", {})
    if not isinstance(cats, dict) or set(cats) - set(CATEGORIES):
        raise ToneError(f"categories must be an object with only: {', '.join(CATEGORIES)}")
    out_cats = dict(DEFAULT_CATEGORIES)
    for name, tone in cats.items():
        if tone not in (*TONES, "default"):
            raise ToneError(f"categories.{name}: not a tone")
        out_cats[name] = tone
    rules_in = raw.get("rules", [])
    if not isinstance(rules_in, list):
        raise ToneError("rules must be a list")
    if len(rules_in) > MAX_RULES:
        raise ToneError(f"at most {MAX_RULES} rules")
    rules, seen = [], set()
    for i, rule in enumerate(rules_in):
        rules.append(_rule(i, rule, seen))
    return {"default": default, "categories": out_cats, "rules": rules}


def _rule(i: int, rule, seen: set) -> dict:
    if not isinstance(rule, dict) or set(rule) - {"match", "name", "tone"}:
        raise ToneError(f"rules[{i}]: expected only match, name and tone")
    match = rule.get("match")
    if not isinstance(match, str) or not match.strip() or len(match.strip()) > MAX_MATCH:
        raise ToneError(f"rules[{i}].match: an app id or site:<key>, at most {MAX_MATCH} characters")
    match = match.strip()
    if match.casefold().startswith("site:"):
        match = "site:" + match[5:].strip().lower()
        if match[5:] not in BUILTIN_SITES:
            raise ToneError(f"rules[{i}].match: unknown site (one of {', '.join(BUILTIN_SITES)})")
    if match.casefold() in seen:
        raise ToneError(f"rules[{i}].match: duplicate")
    seen.add(match.casefold())
    name = rule.get("name")
    if name is not None and (not isinstance(name, str) or len(name.strip()) > MAX_NAME):
        raise ToneError(f"rules[{i}].name: at most {MAX_NAME} characters")
    if rule.get("tone") not in (*TONES, "default"):
        raise ToneError(f"rules[{i}].tone: not a tone")
    return {"match": match, "name": (name or "").strip() or None, "tone": rule["tone"]}


def load(db) -> dict:
    """The stored settings; the defaults while missing or unreadable."""
    raw = db.get_setting(SETTING)
    if raw is None:
        return defaults()
    try:
        return validate(raw)
    except ToneError:
        log.info("dictation tones: the stored settings are not valid; using the defaults")
        return defaults()


def save(db, settings: dict) -> None:
    db.set_setting(SETTING, settings)


# ---------------------------------------------------------------- resolution
def resolve(settings: dict, app_id: str | None, site: str | None,
            category: str | None = None) -> tuple[str, dict]:
    """(the tone, {source, match}) for one take. First match wins: a rule for `site:<key>`, a rule for the app id,
    the site's built-in category, the app's built-in category, the app's declared category (`declared`), the
    default tone. `default` follows the default tone
    and is never returned itself."""
    base = settings["default"]

    def pick(value: str) -> str:
        return base if value == "default" else value

    rules = {r["match"].casefold(): r for r in settings["rules"]}
    if site in BUILTIN_SITES and (r := rules.get(f"site:{site}")):
        return pick(r["tone"]), {"source": "rule", "match": r["match"]}
    if app_id and (r := rules.get(app_id.strip().casefold())):
        return pick(r["tone"]), {"source": "rule", "match": r["match"]}
    if site in BUILTIN_SITES:
        cat = BUILTIN_SITES[site][1]
        return pick(settings["categories"][cat]), {"source": "site", "match": f"site:{site}"}
    if cat := builtin_category(app_id):
        return pick(settings["categories"][cat]), {"source": "category", "match": cat}
    if d := declared_category(category):
        return pick(settings["categories"][d[0]]), {"source": "declared", "match": d[1]}
    return base, {"source": "default", "match": None}


EXPLICIT = {"source": "explicit", "match": None}


# ---------------------------------------------------------------- the console's view
def builtin() -> dict:
    return {"apps": [dict(a) for a in BUILTIN_APPS],
            "sites": [{"key": k, "name": n, "category": c} for k, (n, c) in BUILTIN_SITES.items()]}


def seen(db) -> list[dict]:
    """Distinct apps of the last 90 days' dictation entries (newest first, at most 50): one indexed range read."""
    since = (datetime.now(timezone.utc) - timedelta(days=SEEN_DAYS)).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z")
    rows = db.all("SELECT app_id, MAX(app_name) AS name, app_site AS site, MAX(app_category) AS category, COUNT(*) AS n, MAX(created_at) AS last_at"
                  " FROM dictations WHERE created_at>=? AND (app_id IS NOT NULL OR app_site IS NOT NULL)"
                  " GROUP BY app_id, app_site ORDER BY last_at DESC LIMIT ?", (since, SEEN_LIMIT))
    return [{"app_id": r["app_id"], "name": r["name"], "site": r["site"], "category": r["category"], "count": r["n"], "last_at": r["last_at"]}
            for r in rows]


def view(db) -> dict:
    return {"settings": load(db), "builtin": builtin(), "seen": seen(db)}

