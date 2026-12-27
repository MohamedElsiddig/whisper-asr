"""HTML sanitising, template insertion and HTML->PDF (headless chromium). Shared by all providers and MCP."""
import asyncio
import html
import os
import re
import shutil
import tempfile
from datetime import datetime
from html.parser import HTMLParser

from .prompts import TEMPLATES

ALLOWED_TAGS = {"h1", "h2", "h3", "h4", "p", "div", "span", "b", "strong", "i", "em", "u", "br", "hr", "ul",
                "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "th", "td", "blockquote", "code", "pre",
                "sup", "sub", "small", "caption"}
VOID_TAGS = {"br", "hr"}
# Elements dropped together with everything inside them.
DROP_WITH_CONTENT = {"script", "style", "template", "iframe", "object", "embed", "svg", "math", "noscript",
                     "head", "title", "textarea", "select", "frame", "frameset", "applet", "audio", "video",
                     "canvas", "xml"}
ALLOWED_ATTRS = {"class", "colspan", "rowspan", "dir", "lang"}
_CLASS_RE = re.compile(r"^[A-Za-z0-9 _-]{1,100}$")
_NUM_RE = re.compile(r"^\d{1,2}$")
_LANG_RE = re.compile(r"^[A-Za-z-]{2,10}$")


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0  # depth inside a DROP_WITH_CONTENT element
        self.open: list[str] = []

    def _attrs(self, attrs) -> str:
        parts = []
        for k, v in attrs:
            k = k.lower()
            if k not in ALLOWED_ATTRS or v is None:
                continue
            ok = (_CLASS_RE.match(v) if k == "class" else _NUM_RE.match(v) if k in ("colspan", "rowspan")
                  else v.lower() in ("rtl", "ltr", "auto") if k == "dir" else _LANG_RE.match(v))
            if ok:
                parts.append(f' {k}="{html.escape(v)}"')
        return "".join(parts)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            if tag not in VOID_TAGS:
                self.skip += 1
            return
        if self.skip or tag not in ALLOWED_TAGS:
            return
        self.out.append(f"<{tag}{self._attrs(attrs)}>")
        if tag not in VOID_TAGS:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if not self.skip and tag in ALLOWED_TAGS:
            self.out.append(f"<{tag}{self._attrs(attrs)}>")
            if tag not in VOID_TAGS:
                self.out.append(f"</{tag}>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in ALLOWED_TAGS or tag in VOID_TAGS or tag not in self.open:
            return
        while self.open:  # close anything left open inside it, keeping the tree balanced
            t = self.open.pop()
            self.out.append(f"</{t}>")
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def result(self) -> str:
        self.close()
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def sanitize(fragment: str) -> str:
    """Whitelist sanitiser: drops scripts/styles/frames/media and their contents, event handlers,
    inline styles, links and anything that could load an external resource."""
    s = _Sanitizer()
    s.feed(fragment)
    return s.result()


_TITLE_RE = re.compile(r"<!--\s*title:\s*(.*?)\s*-->", re.I | re.S)
_TYPE_RE = re.compile(r"<!--\s*type:\s*([a-z]+)\s*-->", re.I)


def extract_type(raw: str) -> str:
    """Document A type from `<!-- type: srs|notes|mixed -->`; missing or invalid -> "srs"."""
    m = _TYPE_RE.search(raw or "")
    t = m.group(1).lower() if m else ""
    return t if t in ("srs", "notes", "mixed") else "srs"
_FENCE_RE = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.S)


def extract_body(raw: str) -> tuple[str | None, str]:
    """Model/client output -> (title, inner HTML of div.doc). Accepts a body fragment or a full document."""
    text = raw.strip()
    m = _FENCE_RE.match(text)
    if m:
        text = m.group(1)
    t = _TITLE_RE.search(text)
    title = html.unescape(t.group(1)).strip() if t else None
    b = re.search(r"<body[^>]*>(.*)</body>", text, re.S | re.I)
    if b:
        text = b.group(1)
    d = re.match(r'\s*<div class="doc[^"]*">(.*)</div>\s*$', text, re.S)
    if d:
        text = d.group(1)
    if not title:
        h = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S | re.I)
        title = html.unescape(re.sub(r"<[^>]+>", "", h.group(1))).strip() if h else None
    return title, text


_AR_HEAD = (
    ('<html lang="en">', '<html lang="ar" dir="rtl">'),
    ("— System Requirements</title>", "— متطلبات النظام</title>"),
    ("— Meeting Notes</title>", "— محضر الاجتماع</title>"),
    ('content:"System Requirements — v{{VERSION}} DRAFT"', 'content:"متطلبات النظام — الإصدار {{VERSION}} مسودة"'),
    ('content:"Meeting Notes — v{{VERSION}} DRAFT"', 'content:"محضر الاجتماع — الإصدار {{VERSION}} مسودة"'),
    ('content:"Page " counter(page) " of "', 'content:"صفحة " counter(page) " من "'),
    ("@top-right{", "@top-left{"),
)


def wrap(kind: str, body_html: str, *, title: str, date: datetime, version: str = "0.1",
         doc_type: str = "srs", lang: str = "en") -> str:
    """Insert a sanitised body into the template's <head> (CSS, @page header/footer)."""
    tpl = TEMPLATES[kind]
    head = tpl[: tpl.index("<body>")]
    if kind == "srs" and doc_type in ("notes", "mixed"):
        head = head.replace("— System Requirements</title>", "— Meeting Notes</title>")
        head = head.replace('content:"System Requirements — v', 'content:"Meeting Notes — v')
    if lang == "ar":            # right-to-left, with the strings the template itself prints in Arabic
        for old, new in _AR_HEAD:
            head = head.replace(old, new)
    esc = lambda s: html.escape(s, quote=False)
    css_safe = lambda s: re.sub(r'["\\\n<>]', "", s)
    date_short = date.strftime("%-d %b %Y")
    head = head.replace("<title>{{SYSTEM_NAME}}", "<title>" + esc(title))
    head = head.replace("v{{VERSION}}", "v" + css_safe(version)).replace("{{VERSION}}", css_safe(version))
    head = head.replace("— {{DATE_SHORT}}</title>", "— " + esc(date_short) + "</title>")
    head = head.replace('"Transcript — {{DATE_SHORT}}"', '"Transcript — ' + css_safe(date_short) + '"')
    if kind == "translation" and not re.search(r"<h1[^>]*>[^<]*Translation", body_html):
        head = head.replace("Meeting Transcript — English Translation —", "Meeting Transcript — English —")
    cls = "doc" if kind == "srs" else "doc transcript"
    return f'{head}<body>\n<div class="{cls}">\n{body_html}\n</div>\n</body>\n</html>\n'


def safe_name(s: str, fallback: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-")
    return s[:80] or fallback


def file_name(kind: str, title: str | None, date: datetime, doc_type: str = "srs", lang: str = "en") -> str:
    # `_AR`: safe_name never yields `_`, so an Arabic file can never take an English file's name.
    ar = "_AR" if lang == "ar" else ""
    if kind == "srs" and doc_type in ("notes", "mixed"):
        return f"Meeting-Notes-{date.strftime('%Y-%m-%d')}-{safe_name(title or '', 'Meeting')[:40].strip('-')}{ar}.html"
    if kind == "srs":
        return f"{safe_name(title or '', 'Meeting')}-System-Requirements{ar}.html"
    return f"Conversation-{date.strftime('%Y-%m-%d')}-EN.html"


class PdfError(Exception):
    pass


async def html_to_pdf(chromium: str, html_path: str, pdf_path: str, timeout: float = 120) -> None:
    """Headless chromium print-to-pdf with JavaScript disabled and no network needed."""
    profile = tempfile.mkdtemp(prefix="chromium-")
    args = [chromium, "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-background-networking",
            "--disable-javascript", "--disable-crash-reporter", f"--user-data-dir={profile}", "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}", "file://" + html_path]
    # BUG-13: the app may run as a uid with no passwd entry and no writable HOME (a published image run as the host
    # user); chromium's crash handler and config dirs then fail and no PDF is made. Give it the scratch profile.
    env = {**os.environ, "HOME": profile, "XDG_CONFIG_HOME": profile, "XDG_CACHE_HOME": profile,
           "XDG_DATA_HOME": profile}
    try:
        proc = await asyncio.create_subprocess_exec(*args, env=env, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            _, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise PdfError("chromium timed out")
        if not os.path.exists(pdf_path) or os.path.getsize(pdf_path) == 0:
            raise PdfError("chromium produced no PDF: " + err.decode(errors="replace").strip()[-300:])
    except FileNotFoundError:
        raise PdfError(f"chromium not found at {chromium}")
    finally:
        shutil.rmtree(profile, ignore_errors=True)
