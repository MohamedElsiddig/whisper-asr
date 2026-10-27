"""Wiring checks for the worker's own dashboard (`static/`), no server import and no browser needed.

The dashboard is plain HTML/CSS/JS, so these are text assertions on the files the worker serves: they catch
the regressions that matter (the logo losing its link, the token header disappearing, transcription UI
creeping back into a statistics page, the page going back to a manual-refresh-only poll). The behaviour
itself was verified in Chromium against a stub worker; see `worker/cuda/README.md` → "Dashboard".

Design source: `design/dashboard/spec-stats-only.md` (change #53).
"""

import pathlib
import re
import unittest

STATIC = pathlib.Path(__file__).resolve().parent.parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


class DashboardShellTests(unittest.TestCase):
    def assert_absent(self, needle, haystack, where):
        self.assertFalse(needle in haystack, f"{needle!r} must not be in {where}")

    def test_the_logo_links_to_the_console_in_a_new_tab(self):
        brand = re.search(r"<a[^>]*id=\"brand-link\"[^>]*>", HTML).group(0)
        self.assertIn('target="_blank"', brand)
        self.assertIn('rel="noopener"', brand)                      # a worker page must not become the opener
        self.assertIn("Open the Whisper ASR app", brand)
        self.assertIn("location.hostname", JS)                      # derived, so :9000 and a LAN address both work
        self.assertIn(":8010", JS)
        self.assertIn("app=", JS)                                   # ?app= override, remembered
        self.assertIn('"whisper-asr-app-url"', JS)

    def test_there_is_one_statistics_screen_and_no_router(self):
        self.assertEqual(HTML.count("<h1"), 1)
        self.assertIn("<h1>Statistics</h1>", HTML)
        for heading in ("h-speed", "h-hw", "gate-title"):           # the three content headings + the gate
            self.assertIn(f'id="{heading}"', HTML)
        # no nav rail, no hash router, no page-title switcher
        self.assert_absent('class="nav"', HTML, "the markup")
        self.assert_absent("data-route", HTML, "the markup")
        self.assert_absent("hashchange", JS, "the page script")
        self.assert_absent("location.hash", JS, "the page script")
        self.assert_absent("#/transcribe", HTML, "the markup")
        self.assert_absent("#/transcribe", JS, "the page script")
        self.assert_absent('id="page-title"', HTML, "the markup")
        # U4: no /docs link — it is behind WORKER_TOKEN and a plain <a> cannot send the header
        self.assert_absent('href="/docs"', HTML, "the markup")
        self.assert_absent("API reference", HTML, "the markup")
        self.assertIn("a plain <a> cannot send", HTML)               # the reason stays next to where it was

    def _slice(self, start, end):
        i = JS.index(start)
        return JS[i:JS.index(end, i)]

    def test_the_speed_chart_polls_at_500_ms_and_system_at_10_s(self):
        self.assertEqual(int(re.search(r"const STATS_MS = (\d+);", JS).group(1)), 500)
        self.assertEqual(int(re.search(r"const SYSTEM_MS = (\d+);", JS).group(1)), 10000)

        # the two cadences are separate groups: a 500 ms tick must never re-fetch system facts
        stats_fn = self._slice("async function pollStats()", "async function refreshSystem")
        self.assertIn('"/api/stats"', stats_fn)
        self.assertNotIn("/api/system", stats_fn)
        system_fn = self._slice("async function pollSystem()", "let rafId = 0;")
        self.assertIn('"/api/system"', system_fn)
        self.assertNotIn("/api/stats", system_fn)

        # no jobs API and no /health at all: the pill is derived from the stats sample and `active`
        self.assert_absent("/api/jobs", JS, "the page script")
        self.assert_absent("/health", JS, "the page script")

        # overlapping 500 ms ticks are skipped, not stacked
        self.assertIn("state.statsPromise", JS)
        self.assertIn("if (state.systemTimer) return;", JS)     # one system timer, not a stack
        self.assertIn("clearTimeout(state.statsTimer)", JS)      # one stats chain, rescheduled by hand
        self.assertIn("state.systemTimer", JS)

    def test_the_stats_feed_is_one_request_in_flight_with_backoff_and_a_timeout(self):
        self.assertEqual(int(re.search(r"const REQUEST_TIMEOUT = (\d+);", JS).group(1)), 4000)
        self.assertEqual(int(re.search(r"const BACKOFF_MAX = (\d+);", JS).group(1)), 8000)
        self.assertEqual(int(re.search(r"const SLOW_RETRY_MS = (\d+);", JS).group(1)), 30000)
        self.assertIn("new AbortController()", JS)
        self.assertIn("controller.abort()", JS)
        self.assertIn("STATS_MS * 2 ** state.statsFails", JS)        # 0.5 → 1 → 2 → 4 → 8 s
        self.assertIn("nextStats(SLOW_RETRY_MS)", JS)               # a rejected token must not hammer the worker
        self.assertIn("if (state.statsPromise)", JS)

    def test_the_page_pauses_while_hidden_and_keeps_the_last_data(self):
        self.assertIn("visibilitychange", JS)                       # pauses while hidden, resumes at once
        self.assertIn("beforeunload", JS)
        self.assertIn("pagehide", JS)
        self.assertIn('setLive("paused")', JS)
        self.assertIn("Reconnecting", JS)                           # one dropped poll is not an outage
        self.assertIn("if (document.hidden) return;", JS)

    def test_the_removed_transcription_ui_is_gone(self):
        for gone in (
            "dropzone", "rec-btn", "file-input", "pick-btn", "Drop a recording here", "New transcription",
            "Request log", "log-body", "view-history", "view-transcribe", "view-system", "hist-body",
            'id="tbox"', 'id="transcript"', "res-name", "copy-btn", "srt-btn", "vtt-btn", "new-btn",
            'type="file"', "data-route", "<form",
        ):
            self.assert_absent(gone, HTML, "the statistics page")
        for gone in (
            "MediaRecorder", "getUserMedia", "mediaDevices", "navigator.mediaDevices", "FormData",
            "dataTransfer", "upload(", "pollJob", "paintJob", "openJob", "loadLog", "loadHistory",
            "paintLog", "/api/jobs", "download(", "clipboard",
        ):
            self.assert_absent(gone, JS, "the statistics page script")
        # every id the script touches still exists (a dangling addEventListener throws at boot)
        for used in set(re.findall(r'\$\("([a-z0-9-]+)"\)', JS)):
            self.assertIn(f'id="{used}"', HTML, f'the script uses #{used} but the markup does not have it')

    def test_the_kpi_strip_and_hardware_block_carry_the_contract(self):
        for copy in ("Throughput", "× realtime", "GPU memory", "Audio processed", "min today",
                     "Hardware &amp; model", "Processing speed", "Loaded in VRAM", "Models installed",
                     "Records kept", "Idle unload", "Max upload"):
            self.assertIn(copy, HTML)
        for field in ("median_speed", "audio_s_today", "jobs_today", "failed_today", "peak_speed", "gpu",
                      "vram_used_mb", "vram_total_mb", "vram_free_mb", "util_pct", "temp_c",
                      "loaded_models", "max_loaded", "jobs_retained", "idle_unload_min", "max_upload_mb",
                      "uptime_s", "queue", "active"):
            self.assertIn(field, JS, f"the page must read {field} from the API")
        self.assertIn("median of the last 7 finished", HTML)
        self.assertIn("if (sec >= 3600)", JS)                       # audio above an hour is "1 h 32 m"
        self.assertIn("/ 1024).toFixed(1)", JS)                     # VRAM in GB with one decimal
        self.assertIn(" °C", JS)

    def test_the_finished_series_is_only_redrawn_when_it_changes(self):
        self.assertIn("function seriesSignature(", JS)
        draw = self._slice("function drawChart()", "/* Hover and ←/→/Esc")
        # the finished line is written in exactly one place, behind the series signature guard
        self.assertEqual(JS.count('$("chart-finished").innerHTML'), 1)
        # U3: geometry, not just the series — a grown y-domain or a live point changes every coordinate
        self.assertIn("const finishedKey = `${state.seriesSig}@${w}x${h}@${state.yMax}@${silent ? \"idle\" : \"live\"}`;", draw)
        self.assertIn("state.yMax", draw[draw.index("const finishedKey"):draw.index("const finishedKey") + 140])
        self.assertIn('silent ? "idle" : "live"', draw)
        self.assertIn("if (state.finishedSig !== finishedKey)", draw)
        self.assertLess(draw.index("if (state.finishedSig !== finishedKey)"),
                        draw.index('$("chart-finished").innerHTML'))
        # the live point is the only thing the 0.5 s tick rewrites
        self.assertIn('$("chart-live").innerHTML', draw)
        # no invented points: the line is built from state.series only
        self.assertIn("series.map((p, i) =>", JS)
        self.assertIn("requestAnimationFrame", JS)
        self.assertIn("if (key === state.drawKey) return;", JS)
        # a grow-only y-domain per session: a 0.5 s refresh cannot rescale history
        self.assertIn("Math.max(10, Math.ceil(top))", JS)
        self.assertIn("if (want > state.yMax)", JS)

    def test_the_live_value_comes_from_active_and_the_window_is_named(self):
        self.assertIn("function liveRate()", JS)
        self.assertIn('a.phase === "loading"', JS)                  # loading model: no fake rate
        self.assertIn("elapsed >= 0.5", JS)                         # never a rate from a single sample
        self.assertIn("× live", JS)
        self.assertIn("× latest", JS)
        self.assertIn("finished job", JS)                           # the window is named, never "now"
        self.assert_absent("× now", JS, "the page script")
        self.assert_absent("chart-now", JS, "the page script")
        self.assertIn('active.phase === "loading" ? "loading model" : "transcribing"', JS)
        self.assertIn("Transcribing at ${Math.round(live)}× realtime.", JS)   # announced on a whole number only

    def test_a_401_raises_the_one_field_token_gate(self):
        self.assertIn('id="gate-wrap"', HTML)
        self.assertIn('id="gate-input"', HTML)
        self.assertIn('id="gate-save"', HTML)
        self.assertIn('id="token-panel"', HTML)
        self.assertIn('type="password"', HTML)
        self.assertIn("Worker token needed", HTML)
        self.assertIn("Token rejected", JS)
        self.assertIn("This worker asks for its token before it reports anything. Paste it once — this browser remembers it.", HTML)
        self.assertIn("It stays in this browser only.", HTML)
        self.assertIn('token: "Token required"', JS)              # the state's words, never "offline"
        self.assertIn("That token was not accepted. Check WORKER_TOKEN on the worker and paste it again.", JS)
        self.assertIn("Cannot reach the worker — check that it is running.", JS)
        self.assertIn('headers.set("X-Worker-Token"', JS)
        self.assertIn('"whisper-asr-worker-token"', JS)
        self.assertIn("res.status === 401", JS)                     # one place notices, not a dozen catch blocks
        self.assertIn("Checking…", JS)
        self.assertIn("Forget token", HTML)
        # no "offline" claim when the truth is "no token yet"
        self.assert_absent('"offline"', JS, "the page script")

    def test_the_token_never_reaches_the_url_a_log_or_the_dom(self):
        self.assert_absent("?token=", JS, "the page script")
        self.assert_absent("token=", JS, "the page script")          # not even in a query string it builds
        self.assert_absent("console.", JS, "the page script")        # and never logged
        self.assert_absent("document.cookie", JS, "the page script")
        self.assertNotIn("location.search", JS.replace('new URLSearchParams(location.search).get("app")', ""))
        for match in re.finditer(r"innerHTML\s*=\s*(.+)", JS):
            self.assert_absent("state.token", match.group(1), "an innerHTML assignment")
            self.assert_absent("token-msg", match.group(1), "an innerHTML assignment")
        # X-Worker-Token is set in exactly one place, on the request headers, against this worker only
        self.assertEqual(JS.count('headers.set("X-Worker-Token"'), 1)
        self.assertIn('fetch(path,', JS)

    def test_an_app_session_is_used_without_a_token_and_says_so(self):
        """Owner decision 2026-10-27: the app hands over a session cookie, so the gate never appears."""
        self.assertIn("session: false,", JS)
        self.assertIn('stats.data.session === true', JS)
        self.assertIn('text = "Signed in"', JS)
        self.assertIn("function noteSession()", JS)
        self.assertIn("Dashboard session started", JS)
        self.assertIn("state.session = false;", JS)                 # a 401 clears it (the cookie expired)
        # the session is never read or written by this script: it is HttpOnly by design
        self.assert_absent("whisper_worker_session", JS, "the page script")
        # the token gate and its field stay the fallback for a direct/advanced visit
        self.assertIn('id="gate-input"', HTML)

    def test_the_session_can_be_signed_out_from_the_access_row(self):
        """W2: the cookie is HttpOnly, so the page offers a Sign out control that asks the worker to drop it."""
        self.assertIn('id="signout-btn"', HTML)
        self.assertRegex(HTML, r'(?s)id="auth-row".*?id="signout-btn"')  # in the Access row, not the header
        self.assertIn("function paintSignOut()", JS)
        self.assertIn('$("signout-btn").hidden = !state.session;', JS)  # only while the cookie is the credential
        # the rail is hidden below 900 px, so the token panel carries the same action for a phone
        self.assertRegex(HTML, r'(?s)id="token-panel".*?id="signout-panel"')
        self.assertIn('$("signout-panel").hidden = !state.session;', JS)
        self.assertIn('$("signout-panel").addEventListener("click", signOut);', JS)
        self.assertIn('const LOGOUT_PATH = "/dashboard/logout";', JS)
        self.assertIn("await fetch(LOGOUT_PATH, { method: \"POST\"", JS)
        self.assertIn("location.reload();", JS)

    def test_status_is_announced_once_and_not_at_2_hz(self):
        self.assertIn('id="sr-status"', HTML)
        self.assertIn('aria-live="polite"', HTML)
        self.assertIn("function announce(", JS)
        self.assertIn("if (!text || text === state.announced) return;", JS)
        chart = HTML[HTML.index('<div class="chartbox"'):HTML.index("</section>", HTML.index('<div class="chartbox"'))]
        self.assert_absent("aria-live", chart, "the 2 Hz chart")                         # the 2 Hz number is never a live region

    def test_hidden_panels_really_hide(self):
        # component rules set display, which beats the UA [hidden] rule; without this the gate and the
        # statistics were painted on top of each other (found 2026-10-27).
        self.assertIn("[hidden] { display: none !important; }", CSS)

    def test_a_typed_token_is_a_draft_sent_by_the_probe_only(self):
        # V1 (QA: a 2 Hz tick carried the draft, 401'd, and blanked the live dashboard mid-paste)
        self.assert_absent("pendingToken", JS, "the page script")     # no global draft exists at all
        api = self._slice("function apiHeaders(extra, token)", "async function apiFetch(path")
        self.assertIn("const value = token !== undefined ? token : state.token;", api)
        self.assert_absent("pendingToken", api, "the request headers")
        self.assertIn("async function probeToken(value)", JS)
        self.assertIn('getJSON("/api/stats", { token: value, quiet: true })', JS)
        self.assertIn("if (res.status === 401 && !quiet && sent === state.token) handleUnauthorized();", JS)
        submit = self._slice("async function submitToken(inputId)", '$("token-btn").addEventListener')
        self.assertIn("status = await probeToken(value);", submit)
        # the probe is the only request that carries the draft: no refreshStats() before the stored-token check
        self.assert_absent("refreshStats(", submit.split("if (state.token)")[0], "the draft probe")
        # nothing is written to localStorage before a 200
        self.assertLess(submit.index('if (status === "ok")'), submit.index("setToken(value);"))
        after_ok = submit.split("setToken(value);", 1)
        self.assertEqual(len(after_ok), 2, "the success branch must store the token")
        self.assert_absent("setToken(", after_ok[1], "the rejection and network-error paths")
        self.assertIn("input.value = value;", submit)
        # a credential-less tick must not downgrade "Token rejected" back to "Token needed" 500 ms later
        self.assertIn('const next = hasCredential || state.auth === "rejected" ? "rejected" : "needed";', JS)

    def test_a_rejected_draft_keeps_the_panel_open_and_says_the_saved_token_still_works(self):
        # V2 (QA: 0 frames of rejection text, no toast, panel closed ~40 ms after a wrong paste)
        self.assertIn('const TOKEN_REJECTED_SAVED = "That token was not accepted — still using the saved one.";', JS)
        self.assertIn("const TOKEN_UNCHECKED_SAVED = \"Couldn't check that token — still using the saved one.\";", JS)
        submit = self._slice("async function submitToken(inputId)", '$("token-btn").addEventListener')
        saved = submit[submit.index("if (stored === \"ok\")"):submit.index("// No usable stored token")]
        self.assertIn("openTokenPanel({ draft: value, message: saved });", saved)
        self.assertIn("toast(saved, true);", saved)
        self.assertIn('setAuth("ok");', saved)                      # the live data is restored
        self.assert_absent("closeTokenPanel", saved, "the saved-token branch")   # the panel stays open
        # only a rejection with no working stored token escalates to the gate
        self.assertIn("// No usable stored token: only the gate is left.", submit)
        self.assertIn('setAuth("rejected");', submit)

    def test_forget_token_lands_focus_on_the_gate_field(self):
        # V3 (QA: `afterClear.focused: ""` — focus fell to <body> because the token button is hidden)
        close = self._slice("function closeTokenPanel", "function handleUnauthorized")
        self.assertIn('else if (!$("gate-wrap").hidden) $("gate-input").focus();', close)
        self.assertIn('if (!$("token-btn").hidden) $("token-btn").focus();', close)

    def test_a_stale_gpu_sample_is_named_and_dimmed_not_shown_as_current(self):
        # V4: `/api/stats.gpu` is cached; `gpu_sampled_at` (epoch seconds) says how old it is
        self.assertIn("const GPU_STALE_S = 30;", JS)
        self.assertIn("state.gpuSampledAt = num(s.gpu_sampled_at);", JS)
        self.assertIn("function paintGpuFreshness()", JS)
        self.assertIn("function gpuStale()", JS)
        self.assertIn("return !!state.statsGpu && age != null && age > GPU_STALE_S;", JS)
        self.assertIn("const temp = gpuStale() ? null : tempNow();", JS)   # no stale °C in the pill
        self.assertIn("`GPU sampled ${fmtAge(age)} ago`", JS)            # title / tooltip
        self.assertIn("`${fmtAge(age)} old`", JS)                      # inline note on the label row
        for id_ in ("kpi-vram", "kpi-vram-total", "kpi-vram-bar", "hw-free", "hw-temp"):
            self.assertIn(f'"{id_}"', JS)
        self.assertIn('id="kpi-vram-note"', HTML)
        self.assertIn(".stale-value { opacity: .55; }", CSS)

    def test_a_401_for_a_previous_credential_is_ignored(self):
        # W1 (review: a slow poll's 401 landing after a successful save re-gated the page and announced a false
        # "That token was not accepted.")
        api = self._slice("async function apiFetch(path", "async function getJSON(")
        self.assertIn("const sent = token !== undefined ? token : state.token;", api)
        self.assertIn("headers: apiHeaders(rest.headers, sent)", api)
        self.assertIn("if (res.status === 401 && !quiet && sent === state.token) handleUnauthorized();", api)
        # the poller classifies a 401 the same way: a stale one is not "unauthorized" and must not slow the feed
        poll = self._slice("async function pollStats()", "async function refreshSystem")
        self.assertIn("const sent = state.token;", poll)
        self.assertIn('return sent === state.token ? "unauthorized" : "stale";', poll)
        self.assertIn('result === "ok" || result === "stale" ? STATS_MS', JS)
        # the same race must not drop the fresh chain into the 30 s slow probe either
        tick = self._slice("function nextStats(delay)", "function startSystemTimer")
        self.assertIn("const gen = ++state.statsGen;", tick)
        self.assertEqual(tick.count("if (gen !== state.statsGen) return;"), 2)
        # Forget token is safe with the same rule: the re-poll carries "" and still gates
        clear = self._slice('$("token-clear").addEventListener', 'document.addEventListener("keydown"')
        self.assertIn('setToken("");', clear)

    def test_a_saved_token_returns_focus_and_is_announced_once(self):
        submit = self._slice("async function submitToken(inputId)", '$("token-btn").addEventListener')
        self.assertIn("closeTokenPanel();", submit)                  # focus back to #token-btn after a save
        self.assert_absent("closeTokenPanel({ restoreFocus: false })", submit, "the success branch")
        # the Save button is disabled while probing, which blurs it to <body>: focus is restored afterwards
        self.assertIn('if (!$("token-btn").hidden) $("token-btn").focus();', submit)
        # one polite announcement: the inline status region keeps the copy, the toast is visual only
        self.assertIn('id="toast" aria-hidden="true"', HTML)
        self.assert_absent('id="toast" role="status"', HTML, "the toast")
        self.assertIn('id="token-msg" role="status"', HTML)
        self.assertIn('announce("Token accepted — live data restored");', JS)

    def test_dead_code_is_not_shipped(self):
        # V5: refreshAll() had no caller
        self.assert_absent("refreshAll", JS, "the page script")

    def test_a_paint_failure_degrades_to_stale_and_keeps_the_feed_alive(self):
        # U2 (QA: one thrown paint exception → 0 /api/stats requests for 6 s, badge still "Live")
        tick = self._slice("function nextStats(delay)", "function startSystemTimer")
        self.assertIn("} catch {", tick)
        self.assertIn("state.statsFails += 1;", tick)
        self.assertIn("} finally {", tick)
        self.assertLess(tick.index("} finally {"), tick.index("nextStats(result === \"unauthorized\""),
                        "the next poll must be scheduled inside the finally")
        # a fresh sample that cannot be painted counts as a bad sample, so the badge cannot lie
        stats_fn = self._slice("async function pollStats()", "async function refreshSystem")
        self.assertIn("try {\n        paintStats(stats.data);", stats_fn)
        self.assertIn("state.statsFails += 1;", stats_fn)
        self.assertIn("return \"fail\"", stats_fn)
        # malformed payload entries are filtered, never trusted (a `null` point used to throw)
        self.assertIn("const isPoint = (p) => !!p && typeof p === \"object\" && num(p.speed) != null;", JS)
        self.assertIn(".filter(isPoint)", JS)
        self.assertIn('if (!s || typeof s !== "object") return;', JS)
        self.assertIn('Array.isArray(s && s.series) ? s.series : []', JS)

    def test_the_live_rate_is_announced_once_per_job(self):
        # U5: one announcement per job, not one per whole-number crossing
        self.assertIn("state.announcedJob", JS)
        self.assertIn('const jobKey = active ? String(active.job_id || "live") : "";', JS)
        self.assertIn("jobKey !== state.announcedJob", JS)
        stats_fn = self._slice("function paintStats(s)", "/* ---------------- system ----------------")
        self.assertEqual(stats_fn.count("Transcribing at"), 1)
        self.assertLess(stats_fn.index("jobKey !== state.announcedJob"), stats_fn.index("Transcribing at"))

    def test_the_job_chip_cannot_reflow_the_plot(self):
        # U6: a fixed header height keeps #chartbox from shrinking 8 px when "transcribing" appears
        self.assertIn(".chartcard .card-hd { height: 48px;", CSS)

    def test_a_null_stats_gpu_block_falls_back_instead_of_claiming_zero(self):
        # U7: /api/stats.gpu is cache-only now and may be null until /api/system fills it
        self.assertIn('state.statsGpu = s.gpu && typeof s.gpu === "object" ? s.gpu : null;', JS)
        self.assertIn("state.statsGpu || state.sysGpu", JS)           # the system block is the fallback
        self.assertIn('setText("kpi-vram", g ? "n/a" : "—")', JS)     # unknown reads "—", never "0 GB"
        self.assertIn('num(c) == null ? "—"', JS)                     # and never "0 °C"

    def test_the_aa_token_fixes_are_applied(self):
        self.assertIn("--muted: #5f6b80", CSS)                       # was #667085 (4.47:1)
        self.assertIn("--ok-ink: #0f6c4a", CSS)                      # green text, light
        self.assertIn("--ok-ink: #34d399", CSS)                      # green text, dark
        self.assertIn("var(--ok-ink)", CSS)
        self.assertIn("@media (max-width: 900px)", CSS)
        self.assertIn("prefers-reduced-motion", CSS)
        for dead in (".dropzone", ".transcript", ".result-ft", ".sysgrid", ".log table", ".hist"):
            self.assert_absent(dead, CSS, "the stylesheet")


if __name__ == "__main__":
    unittest.main()
