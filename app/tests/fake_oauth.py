"""P12 S3: fake Microsoft / Google for the sign-in and sync tests: one httpx MockTransport (no socket) that answers the
token endpoints, Graph (`/me`, `/me/calendarView`) and Google (`events.list`). Never a real host, id or key."""
import httpx

MS, GOOGLE_TOKEN, GRAPH, GAPI = "login.fake", "oauth.google.fake", "graph.fake", "gapi.fake"
BASES = {"oauth_ms_base": f"https://{MS}", "oauth_google_base": f"https://{GOOGLE_TOKEN}",
         "graph_base": f"https://{GRAPH}/v1.0", "google_api_base": f"https://{GAPI}",
         "ms_client_id": "<client-id>", "google_client_id": "<client-id>", "google_client_secret": "<client-secret>"}


class FakeProviders:
    def __init__(self, email="owner@example.com"):
        self.email, self.requests, self.forms = email, [], []
        self.graph_items: list[dict] = []
        self.google_items: list[dict] = []
        self.token_error: tuple[int, dict] | None = None      # answer to every token call
        self.api_status = 200                                 # answer to every Graph / Google call
        self.refresh_token, self.n = "RT-secret-1", 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if path.endswith("/token"):
            form = dict(httpx.QueryParams(request.content.decode()))
            self.forms.append(form)
            if self.token_error:
                return httpx.Response(self.token_error[0], json=self.token_error[1])
            if form["grant_type"] == "authorization_code" and form["code"] != "good-code":
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.n += 1
            return httpx.Response(200, json={"access_token": f"AT-{self.n}", "refresh_token": self.refresh_token,
                                             "expires_in": 3600, "scope": form.get("scope") or "calendar.events.readonly"})
        if self.api_status != 200:
            return httpx.Response(self.api_status, json={"error": "nope"})
        if not request.headers.get("authorization", "").startswith("Bearer AT-"):
            return httpx.Response(401, json={})
        if host == GRAPH and path.endswith("/me"):
            return httpx.Response(200, json={"mail": self.email})
        if host == GRAPH and path.endswith("/me/calendarView"):
            return httpx.Response(200, json={"value": self.graph_items})
        if host == GAPI and path.endswith("/calendars/primary/events"):
            return httpx.Response(200, json={"summary": self.email, "items": self.google_items})
        return httpx.Response(404)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
