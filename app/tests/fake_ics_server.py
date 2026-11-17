"""P5 S3: a fake calendar host for the ICS tests: an httpx transport (no socket, no DNS) that serves bodies by path,
with ETag/If-None-Match -> 304, redirects, 404, an oversized body and a non-calendar page. Fixtures are built
relative to "now" (the cache window moves), with invented people (Alex Example, Sam Sample) and example.com emails."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

MAX = 5 << 20


class FakeIcs:
    def __init__(self):
        self.routes: dict[str, dict] = {}
        self.requests: list[httpx.Request] = []

    def serve(self, path: str, body: bytes = b"", status: int = 200, etag: str | None = None,
              location: str | None = None) -> None:
        self.routes[path] = {"body": body, "status": status, "etag": etag, "location": location}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(request.url.path)
        if route is None:
            return httpx.Response(404)
        if route["location"]:
            return httpx.Response(302, headers={"location": route["location"]})
        if route["etag"] and request.headers.get("if-none-match") == route["etag"]:
            return httpx.Response(304)
        return httpx.Response(route["status"], content=route["body"],
                              headers={"etag": route["etag"]} if route["etag"] else {})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def oversized() -> bytes:
    return b"BEGIN:VCALENDAR\r\n" + b"X" * (MAX + 1)


NOT_ICS = b"<html><body>Sign in to see this calendar</body></html>"


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def vevent(uid: str, start: datetime, end: datetime, summary: str, *extra: str) -> str:
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTART:{_utc(start)}", f"DTEND:{_utc(end)}",
                        f"SUMMARY:{summary}", *extra, "END:VEVENT"])


def calendar(now: datetime, *vevents: str, name: str = "alex@example.com") -> bytes:
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Fake//EN", f"X-WR-CALNAME:{name}",
                        *vevents, "END:VCALENDAR", ""]).encode()


def standard(now: datetime) -> bytes:
    """Meet call (2 attendees), recurring standup with an EXDATE and a moved instance, a TZID event, all-day,
    cancelled, and one far outside the window."""
    h = timedelta(hours=1)
    first = now - timedelta(days=5) + timedelta(minutes=30)       # daily; k=4,5,6 are in the window
    inst = lambda k: first + timedelta(days=k)
    ny = (now + h).astimezone(ZoneInfo("America/New_York"))
    return calendar(
        now,
        vevent("meet-1", now + timedelta(minutes=10), now + timedelta(minutes=40), "Planning call",
               "LOCATION:https://meet.google.com/abc-defg-hij",
               "ORGANIZER;CN=Alex Example:mailto:alex@example.com",
               "ATTENDEE;CN=Alex Example;PARTSTAT=ACCEPTED:mailto:alex@example.com",
               "ATTENDEE;CN=Sam Sample;PARTSTAT=TENTATIVE:mailto:sam@example.com"),
        vevent("standup", inst(0), inst(0) + timedelta(minutes=15), "Standup", "RRULE:FREQ=DAILY;COUNT=10",
               f"EXDATE:{_utc(inst(5))}"),
        vevent("standup", inst(6) + h, inst(6) + h + timedelta(minutes=15), "Moved standup",
               f"RECURRENCE-ID:{_utc(inst(6))}"),
        "\r\n".join(["BEGIN:VEVENT", "UID:ny-1", f"DTSTART;TZID=America/New_York:{ny:%Y%m%dT%H%M%S}",
                     f"DTEND;TZID=America/New_York:{(ny + h):%Y%m%dT%H%M%S}", "SUMMARY:Zone check", "END:VEVENT"]),
        "\r\n".join(["BEGIN:VEVENT", "UID:allday-1", f"DTSTART;VALUE=DATE:{now:%Y%m%d}",
                     f"DTEND;VALUE=DATE:{(now + timedelta(days=1)):%Y%m%d}", "SUMMARY:Offsite", "END:VEVENT"]),
        vevent("cancelled-1", now + h, now + 2 * h, "Cancelled sync", "STATUS:CANCELLED"),
        vevent("far-1", now + timedelta(days=10), now + timedelta(days=10, hours=1), "Next week"),
    )
