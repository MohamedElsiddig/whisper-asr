/* whisper-asr worker dashboard — statistics only. Vanilla, no build step, no dependencies.
   This page reports (health, speed, work done); it never transcribes. Transcription lives in the console
   on :8010, which the brand link opens. Owner order, 2026-10-27. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  /* #50 S0: the worker wants WORKER_TOKEN on every API call; this browser keeps it locally and never
     puts it in a URL. The page polls itself so the owner never has to refresh (owner rule, 2026-10-27). */
  const TOKEN_KEY = "whisper-asr-worker-token";
  const SESSION_NOTICE_KEY = "whisper-asr-session-notice";   // per-tab, so a reload does not repeat the toast
  const LOGOUT_PATH = "/dashboard/logout";                   // W2: the worker drops the HttpOnly session cookie
  const APP_KEY = "whisper-asr-app-url";
  const THEME_KEY = "asr-theme";
  const STATS_MS = 500;          // /api/stats: 2 Hz (owner, 2026-10-27)
  const SYSTEM_MS = 10000;       // /api/system: GPU/model facts do not need 2 Hz, nvidia-smi is not free
  const REQUEST_TIMEOUT = 4000;  // a stalled request must never wedge the 0.5 s feed
  const BACKOFF_MAX = 8000;      // 0.5 → 1 → 2 → 4 → 8 s on network/5xx errors, reset on success
  const SLOW_RETRY_MS = 30000;   // a rejected token must not hammer the worker
  const FAILS_TO_UNREACHABLE = 3;

  const TOKEN_REJECTED = "That token was not accepted. Check WORKER_TOKEN on the worker and paste it again.";
  const TOKEN_REJECTED_SAVED = "That token was not accepted — still using the saved one.";
  const TOKEN_UNCHECKED_SAVED = "Couldn't check that token — still using the saved one.";
  const TOKEN_UNREACHABLE = "Cannot reach the worker — check that it is running.";
  const GPU_STALE_S = 30;      // a cached GPU block older than this is shown as stale, never as current

  const state = {
    token: readStored(TOKEN_KEY),
    session: false,              // the app issued a dashboard session cookie (no token to paste)
    auth: "checking",            // checking | ok | needed | rejected
    gateBusy: false,
    statsTimer: null, systemTimer: null, statsPromise: null, systemPromise: null,
    statsDelay: STATS_MS, statsGen: 0, statsFails: 0, statsOk: false,
    statSig: "", seriesSig: "", finishedSig: "", gridKey: "", drawKey: "",
    series: [], active: null, statsGpu: null, sysGpu: null, gpuSampledAt: null, system: null,
    lastGoodAt: 0, wasDown: false, hover: -1, yMax: 0, announced: "", announcedJob: "",
  };

  function readStored(key) {
    try { return localStorage.getItem(key) || ""; } catch { return ""; }
  }
  function writeStored(key, value) {
    try { if (value) localStorage.setItem(key, value); else localStorage.removeItem(key); } catch { /* private mode */ }
  }

  /* ---------------- helpers ---------------- */
  const setText = (id, value) => {
    const el = $(id);
    const text = String(value);
    if (el && el.textContent !== text) el.textContent = text;
  };
  const dotNode = () => {
    const i = document.createElement("i");
    i.className = "dot";
    return i;
  };
  // Number(null) === 0, so an absent value must be filtered first or a missing temperature reads "0 °C"
  const num = (v) => {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    return isFinite(n) ? n : null;
  };
  const fmtGB = (mb) => (num(mb) == null ? "—" : `${(num(mb) / 1024).toFixed(1)} GB`);
  const fmtTemp = (c) => (num(c) == null ? "—" : `${Math.round(num(c))} °C`);
  const fmtUptime = (s) => {
    const n = num(s);
    if (n == null) return "—";
    const h = Math.floor(n / 3600);
    const m = Math.round((n % 3600) / 60);
    return h ? `${h} h ${m} m` : `${m} m`;
  };
  const fmtHM = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "—";
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  };
  const fmtClock = (ms) => {
    if (!ms) return "";
    const d = new Date(ms);
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
  };
  const fmtAudioDur = (s) => {
    const n = num(s);
    if (n == null) return "—";
    const m = Math.floor(n / 60);
    const rest = Math.round(n - m * 60);
    return m > 0 ? `${m}:${String(rest).padStart(2, "0")}` : `${Math.round(n)}s`;
  };
  const fmtEvery = (ms) => (ms >= 1000 ? `${Math.round(ms / 1000)} s` : "0.5 s");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let toastTimer;
  function toast(msg, bad = false) {
    const t = $("toast");
    t.textContent = msg;
    t.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.className = "toast" + (bad ? " bad" : "")), 3200);
  }

  /* One polite live region, updated only when its text really changes: a 2 Hz number must never be
     announced twice a second. */
  function announce(text) {
    if (!text || text === state.announced) return;
    state.announced = text;
    $("sr-status").textContent = text;
  }

  /* ---------------- theme ---------------- */
  const savedTheme = readStored(THEME_KEY);
  document.body.classList.toggle("dark", savedTheme ? savedTheme === "dark" : true);
  $("theme-btn").addEventListener("click", () => {
    const dark = !document.body.classList.contains("dark");
    document.body.classList.toggle("dark", dark);
    writeStored(THEME_KEY, dark ? "dark" : "light");
    state.drawKey = "";
    scheduleDraw();
  });

  /* ---------------- worker token (#50 S0) ---------------- */
  /* Every API call goes through apiFetch so the token rides along as X-Worker-Token and a 401 is noticed
     once, here, instead of in a dozen catch blocks. An unprotected worker never sees a 401, so nothing
     about it changes. The token is never put in a URL, never rendered and never logged. */
  /* V1: `token` is passed explicitly and used by that ONE request. A draft is never the credential of the
     2 Hz pollers, so a wrong paste cannot 401 the live feed while it is being checked. */
  function apiHeaders(extra, token) {
    const headers = new Headers(extra || {});
    const value = token !== undefined ? token : state.token;
    if (value) headers.set("X-Worker-Token", value);
    return headers;
  }

  async function apiFetch(path, opts = {}) {
    const { timeout = REQUEST_TIMEOUT, token, quiet = false, ...rest } = opts;
    // W1: the credential this request is sent with, captured at dispatch. A 401 is only meaningful for the
    // credential that is current *now*; a slow poll sent before setToken()/setAuth("ok") must not re-gate a
    // page that has just been authenticated (and must not announce "That token was not accepted" falsely).
    const sent = token !== undefined ? token : state.token;
    const controller = new AbortController();
    const timer = timeout ? setTimeout(() => controller.abort(), timeout) : null;
    try {
      const res = await fetch(path, {
        cache: "no-store", ...rest, signal: controller.signal, headers: apiHeaders(rest.headers, sent),
      });
      // `quiet`: a probe must not change the page's auth state — submitToken decides what a failure means.
      // The same guard covers Forget token: a re-poll with `""` still gates, an in-flight old credential does not.
      if (res.status === 401 && !quiet && sent === state.token) handleUnauthorized();
      return res;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function getJSON(path, { timeout = REQUEST_TIMEOUT, token, quiet = false } = {}) {
    try {
      const res = await apiFetch(path, { timeout, token, quiet });
      if (!res.ok) return { status: res.status };
      return { status: 200, data: await res.json() };
    } catch { return { status: 0 }; }
  }

  /* The one request that carries a draft. 200 = the worker accepted it; nothing else touches the token. */
  async function probeToken(value) {
    const res = await getJSON("/api/stats", { token: value, quiet: true });
    if (res.status === 200) return "ok";
    return res.status === 401 ? "unauthorized" : "fail";
  }

  const authBlocked = () => state.auth === "needed" || state.auth === "rejected";

  function setToken(value) {
    state.token = String(value || "").trim();
    writeStored(TOKEN_KEY, state.token);
    paintTokenState();
  }

  function setGateMessage(text, kind = "") {
    const el = $("gate-msg");
    el.textContent = text;
    el.className = "gatemsg" + (kind ? " " + kind : "");
  }

  function setTokenMessage(text, kind = "") {
    const el = $("token-msg");
    el.textContent = text;
    el.className = "tokenpanel-status" + (kind ? " " + kind : "");
  }

  function paintTokenState() {
    const has = !!state.token;
    $("token-clear").disabled = !has;
    let kind = "";
    let text = "Checking…";
    if (state.auth === "rejected") { kind = "bad"; text = "Token rejected"; }
    else if (state.auth === "needed") { kind = "warn"; text = "Token needed"; }
    else if (has) { kind = "ok"; text = "Token saved"; }
    else if (state.session) { kind = "ok"; text = "Signed in"; }
    else if (state.auth === "ok") { text = "No token required"; }
    $("auth-row").className = "authrow" + (kind ? " " + kind : "");
    paintSignOut();
    setText("auth-text", text);
  }

  /* W2: the session cookie is HttpOnly, so only the worker can drop it — the page offers the control while the
     cookie is the credential. Two places, one action: the rail's Access row (desktop) and the token panel (the
     rail, and with it the row, is hidden below 900 px). */
  function paintSignOut() {
    $("signout-btn").hidden = !state.session;
    $("signout-panel").hidden = !state.session;
  }

  async function signOut() {
    $("signout-btn").disabled = true;
    $("signout-panel").disabled = true;
    try {
      // same-origin on purpose: the worker refuses a cookie-authenticated write it cannot place on this origin
      await fetch(LOGOUT_PATH, { method: "POST", cache: "no-store", credentials: "same-origin" });
    } catch { /* offline or blocked: the reload below is the honest next step */ }
    location.reload();
  }

  /* The app-issued session (2026-10-27): the page was opened from the app, which handed the worker a one-time
     ticket; the worker set an HttpOnly cookie this script cannot and need not read. /api/stats says
     `session: true` when that cookie is the credential, and the page says "Signed in" instead of asking for a
     token. Announced once per tab (sessionStorage), so a reload stays quiet. */
  function noteSession() {
    if (!state.session || state.token) return;
    try {
      if (sessionStorage.getItem(SESSION_NOTICE_KEY)) return;
      sessionStorage.setItem(SESSION_NOTICE_KEY, "1");
    } catch { /* private mode: the toast is cosmetic, the session still works */ }
    toast("Dashboard session started — this browser needs no token.");
    announce("Dashboard session started.");
  }

  function focusGate() {
    const active = document.activeElement;
    if (active && active !== document.body && active !== $("token-btn") && active !== $("token-input")) return;
    $("gate-input").focus();
  }

  /* The gate and the header panel are two views of one state: the gate when the worker demands a token,
     the panel for the quiet change/forget path once it works. */
  function paintAuth() {
    const blocked = authBlocked();
    const wasHidden = $("gate-wrap").hidden;
    $("gate-wrap").hidden = !blocked;
    $("stack").hidden = blocked;
    $("token-btn").hidden = blocked;
    $("model-chip").hidden = blocked || !state.system;
    $("live-badge").hidden = blocked || state.statsFails >= FAILS_TO_UNREACHABLE;
    if (blocked) {
      $("banner").hidden = true;
      const panel = $("token-panel");
      if (!panel.hidden) {
        panel.hidden = true;
        $("token-btn").setAttribute("aria-expanded", "false");
      }
    }
    if (!blocked) return;

    const rejected = state.auth === "rejected";
    $("gate-title").textContent = rejected ? "Token rejected" : "Worker token needed";
    $("gate").classList.toggle("invalid", rejected);
    $("gate-save").textContent = state.gateBusy ? "Checking…" : rejected ? "Try again" : "Save token";
    $("gate-save").disabled = state.gateBusy || !$("gate-input").value.trim();
    if (wasHidden) {
      setGateMessage("", "");
      focusGate();
    }
  }

  function openTokenPanel({ draft = "", message = "" } = {}) {
    const panel = $("token-panel");
    // the saved token is never rendered, not even in a password field; a draft the owner is fixing is kept
    $("token-input").value = draft;
    setTokenMessage(message);
    panel.hidden = false;
    $("token-btn").setAttribute("aria-expanded", "true");
    $("token-input").focus();
  }

  function closeTokenPanel({ restoreFocus = true } = {}) {
    const panel = $("token-panel");
    const hadFocus = panel.contains(document.activeElement);
    // Move focus out BEFORE hiding: hiding the element that owns focus makes the browser drop it to <body>.
    // V3: the token button is hidden while the gate is up, so the gate's field is the control that matters.
    if (restoreFocus && hadFocus) {
      if (!$("token-btn").hidden) $("token-btn").focus();
      else if (!$("gate-wrap").hidden) $("gate-input").focus();
    }
    panel.hidden = true;
    $("token-btn").setAttribute("aria-expanded", "false");
  }

  function handleUnauthorized() {
    const hasCredential = !!state.token;
    // A rejected paste stays "rejected" — the truth — until another credential is tried or forgotten. Without
    // this, the 500 ms tick that follows (now credential-less) would flip the gate back to "Token needed".
    const next = hasCredential || state.auth === "rejected" ? "rejected" : "needed";
    state.session = false;                 // an expired session cookie is no credential at all
    if (state.systemTimer) {
      clearInterval(state.systemTimer);
      state.systemTimer = null;
    }
    state.statsFails = 0;
    setAuth(next);
    paintReach();
  }

  function setAuth(next) {
    if (state.auth === next) return;
    const previous = state.auth;
    state.auth = next;
    paintAuth();
    paintTokenState();
    paintHealth();
    paintLive();
    if (next === "needed" && previous !== "needed") announce("Worker token required.");
    if (next === "rejected") announce("That token was not accepted.");
  }

  /* Saving asks `/api/stats` once with the new header: a 200 is the only proof the token works. */
  async function submitToken(inputId) {
    const input = $(inputId);
    const value = input.value.trim();
    if (!value) {
      setGateMessage("Paste the token first.", "bad");
      setTokenMessage("Paste the token first.", "bad");
      input.focus();
      return;
    }
    // The typed value is a DRAFT: it is sent by the probe only and written to localStorage only after a 200.
    // A wrong paste must never destroy a working token, and never interrupt the live feed (V1).
    const saveBtn = inputId === "gate-input" ? $("gate-save") : $("token-save");
    state.gateBusy = true;
    saveBtn.disabled = true;
    paintAuth();
    let status = "fail";
    try {
      status = await probeToken(value);
    } finally {
      state.gateBusy = false;
      saveBtn.disabled = false;
      paintAuth();
    }

    if (status === "ok") {
      setToken(value);                      // proven: now it is remembered
      input.value = "";
      setGateMessage("", "");
      setTokenMessage("");
      closeTokenPanel();
      toast("Token accepted — live data restored");
      announce("Token accepted — live data restored");   // the toast is visual only (aria-hidden)
      setAuth("ok");                        // may close the gate, so focus is placed after this
      startLive();
      // the Save button was disabled while probing, which drops focus to <body>; put it somewhere useful
      if (!$("token-btn").hidden) $("token-btn").focus();
      else if (!$("gate-wrap").hidden) $("gate-input").focus();
      return;
    }

    // The draft failed. A stored token may still be the real credential, so re-check with it: the owner keeps
    // the live dashboard and is told, where they are typing, that the saved token is still in use (V2/V6).
    if (state.token) {
      const stored = await refreshStats({ force: true }).catch(() => "fail");
      if (stored === "ok") {
        setAuth("ok");
        startLive();
        const saved = status === "unauthorized" ? TOKEN_REJECTED_SAVED : TOKEN_UNCHECKED_SAVED;
        if (!$("gate-wrap").hidden) setGateMessage(saved, "bad");
        toast(saved, true);
        if (inputId === "token-input") {
          openTokenPanel({ draft: value, message: saved });   // stays open, draft visible, copy next to it
        } else {
          input.value = value;
          setGateMessage(saved, "bad");
          input.focus();
        }
        return;
      }
    }

    // No usable stored token: only the gate is left.
    input.value = value;                    // the draft stays visible so a typo is easy to fix
    if (status === "unauthorized") {
      setAuth("rejected");
      setGateMessage(TOKEN_REJECTED, "bad");
      setTokenMessage(TOKEN_REJECTED, "bad");
    } else {
      setGateMessage(TOKEN_UNREACHABLE, "bad");
      setTokenMessage(TOKEN_UNREACHABLE, "bad");
    }
    paintAuth();
    input.focus();
  }

  $("token-btn").addEventListener("click", () => {
    if ($("token-panel").hidden) openTokenPanel();
    else closeTokenPanel();
  });
  $("token-close").addEventListener("click", () => closeTokenPanel());
  $("token-save").addEventListener("click", () => submitToken("token-input"));
  $("gate-save").addEventListener("click", () => submitToken("gate-input"));
  $("gate-input").addEventListener("input", () => {
    $("gate-save").disabled = state.gateBusy || !$("gate-input").value.trim();
  });
  for (const id of ["token-input", "gate-input"]) {
    $(id).addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); submitToken(id); }
    });
  }
  /* W2: sign out of the app-issued session, from either control (see paintSignOut). */
  $("signout-btn").addEventListener("click", signOut);
  $("signout-panel").addEventListener("click", signOut);
  $("token-clear").addEventListener("click", async () => {    setToken("");
    $("token-input").value = "";
    setTokenMessage("");
    setAuth("needed");                     // forgotten on purpose: the next 401 is "needed", not "rejected"
    closeTokenPanel();                     // V3: with the token button hidden, focus lands on #gate-input
    await refreshStats({ force: true }).catch(() => {});
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("token-panel").hidden) closeTokenPanel();
  });
  document.addEventListener("pointerdown", (e) => {
    const panel = $("token-panel");
    if (panel.hidden) return;
    if (panel.contains(e.target) || $("token-btn").contains(e.target)) return;
    closeTokenPanel({ restoreFocus: false });
  });

  /* ---------------- brand link: open the console ---------------- */
  /* `?app=<url>` overrides and is remembered; otherwise the app is the same host on :8010, which works from
     :9000 on this machine and from a LAN address alike. Never a hard-coded IP. */
  function appUrl() {
    const override = new URLSearchParams(location.search).get("app");
    if (override) {
      try {
        const url = new URL(override);
        if (url.protocol === "http:" || url.protocol === "https:") {
          writeStored(APP_KEY, url.href);
          return url.href;
        }
      } catch { /* a malformed ?app= falls back to the default */ }
    }
    const remembered = readStored(APP_KEY);
    if (remembered) return remembered;
    const host = location.hostname || "127.0.0.1";
    return `http://${host.includes(":") ? `[${host}]` : host}:8010/`;
  }

  /* ---------------- live data (no refresh, pauses when hidden) ---------------- */
  const LIVE_TEXT = { ok: "Live", pending: "Reconnecting…", token: "Token required", paused: "Paused", off: "Unreachable" };
  let liveKind = "";
  function setLive(kind) {
    if (kind === liveKind) return;            // only rewrite on a real change (it is an aria-live region)
    liveKind = kind;
    const badge = $("live-badge");
    const cls = kind === "pending" ? " pending" : kind === "paused" ? " paused" : kind === "ok" ? "" : " bad";
    badge.className = "live" + cls;
    setText("live-text", LIVE_TEXT[kind] || LIVE_TEXT.ok);
  }

  function paintLive() {
    const blocked = authBlocked();
    const down = state.statsFails >= FAILS_TO_UNREACHABLE;
    $("live-badge").hidden = blocked || down;
    if (blocked) { setLive("token"); return; }
    if (down) { setLive("off"); return; }
    if (state.statsFails >= 1) { setLive("pending"); return; }
    if (state.statsOk) setLive("ok");
  }

  function paintHealth() {
    const pill = $("health-pill");
    let text = "checking";
    let kind = "neutral";
    if (state.auth === "needed") { text = "Token needed"; kind = "warn"; }
    else if (state.auth === "rejected") { text = "Token rejected"; kind = "bad"; }
    else if (state.statsFails >= FAILS_TO_UNREACHABLE) { text = "Unreachable"; kind = "bad"; }
    else if (!state.statsOk) { text = "checking"; kind = "neutral"; }
    else if (state.active && state.active.phase === "loading") { text = "Loading model"; kind = "neutral"; }
    else {
      // a temperature from a stale GPU sample is not shown here either: "Healthy" alone is the honest pill
      const temp = gpuStale() ? null : tempNow();
      text = temp == null ? "Healthy" : `Healthy · ${Math.round(temp)} °C`;
      kind = "";
    }
    if (pill.dataset.text === text) return;
    pill.dataset.text = text;
    pill.className = "pill" + (kind ? " " + kind : "");
    pill.replaceChildren(dotNode(), document.createTextNode(" " + text));
  }

  function tempNow() {
    const g = state.statsGpu || state.sysGpu;
    return g ? num(g.temp_c) : null;
  }

  /* ---------------- GPU sample freshness (V4) ---------------- */
  /* `/api/stats.gpu` is the worker's cached block; `gpu_sampled_at` (epoch seconds) says when it was read.
     Past GPU_STALE_S the VRAM/temperature values are dimmed and named, instead of being presented as current.
     Quiet on purpose: no banner, and never 0 GB / 0 °C. */
  function gpuAgeS() {
    if (state.gpuSampledAt == null) return null;
    const age = Date.now() / 1000 - state.gpuSampledAt;
    if (!isFinite(age)) return null;
    return Math.max(0, age);                  // a clock skew reads as fresh, never as a negative age
  }

  const fmtAge = (s) => (s < 90 ? `${Math.max(1, Math.round(s))} s`
    : s < 3600 ? `${Math.max(1, Math.floor(s / 60))} min`
    : Math.max(1, Math.floor(s / 3600)) + " h " + Math.floor((s % 3600) / 60) + " min");

  function gpuStale() {
    const age = gpuAgeS();
    // only the cached stats block can be old; with `gpu: null` the values come from the 10 s system poll
    return !!state.statsGpu && age != null && age > GPU_STALE_S;
  }

  function paintGpuFreshness() {
    const age = gpuAgeS();
    const stale = gpuStale();
    const full = stale ? `GPU sampled ${fmtAge(age)} ago` : "";      // the tooltip / title
    const short = stale ? `${fmtAge(age)} old` : "";                  // the inline note (fits a phone tile)
    for (const id of ["kpi-vram", "kpi-vram-total", "kpi-vram-bar", "hw-free", "hw-temp"]) {
      const el = $(id);
      el.classList.toggle("stale-value", stale);
      if (stale) el.title = full;
      else el.removeAttribute("title");
    }
    const noteEl = $("kpi-vram-note");
    noteEl.hidden = !stale;
    if (stale) setText("kpi-vram-note", short);
    paintHealth();                             // the pill must stop quoting a stale temperature too
  }

  /* Two cadences: `/api/stats` is a pure in-memory read of the job store (no nvidia-smi, no inference), so
     2 Hz costs nothing; the rest of the page moves every 10 s. The job list and the health probe are not
     polled at all — the health pill is derived from the last successful stats sample and from `active`. */
  async function refreshStats({ force = false } = {}) {
    // A 500 ms tick must not stack requests: while one is in flight, the tick is skipped. A caller that
    // has to see a just-saved token waits for it and then takes a fresh sample instead.
    if (state.statsPromise) {
      if (!force) return state.statsPromise;
      await state.statsPromise.catch(() => {});
    }
    state.statsPromise = pollStats().finally(() => { state.statsPromise = null; });
    return state.statsPromise;
  }

  async function pollStats() {
    const sent = state.token;                  // the credential this sample is sent with
    const stats = await getJSON("/api/stats");
    if (stats.status === 401) {
      // W1: a 401 for a credential that is no longer current is stale — it must not gate, and must not push
      // the chain that was just restarted into the 30 s slow probe.
      return sent === state.token ? "unauthorized" : "stale";
    }
    if (stats.status === 200) {
      state.statsOk = true;
      state.lastGoodAt = Date.now();
      state.session = !!(stats.data && stats.data.session === true);
      setAuth("ok");
      try {
        paintStats(stats.data);
      } catch {
        // U2: data arrived but could not be shown. Do NOT clear the streak here — a persistent paint bug
        // must keep accumulating so the page reaches the banner instead of sitting on "Reconnecting…".
        state.statsFails += 1;
        state.statsOk = false;
        try { paintReach(); } catch { /* never let a paint bug escape */ }
        return "fail";
      }
      state.statsFails = 0;                   // only a sample that was actually shown clears the streak
      paintLive();
      paintHealth();
      noteSession();
      return "ok";
    }
    state.statsFails += 1;
    state.statsOk = false;
    try {
      paintLive();
      paintHealth();
      paintReach();
    } catch { /* a paint bug must not escape the poll */ }
    return "fail";                            // 5xx or a network error: back off, keep the last values
  }

  async function refreshSystem({ force = false } = {}) {
    if (state.systemPromise) {
      if (!force) return state.systemPromise;
      await state.systemPromise.catch(() => {});
    }
    state.systemPromise = pollSystem().finally(() => { state.systemPromise = null; });
    return state.systemPromise;
  }

  async function pollSystem() {
    const res = await getJSON("/api/system");
    if (res.status === 401) return "unauthorized";
    if (res.status !== 200) return "fail";     // the stats feed owns the reachability state
    paintSystem(res.data);
    return "ok";
  }

  let rafId = 0;
  function scheduleDraw() {
    if (rafId) return;                        // at most one frame per sample: ≤ 2 Hz of drawing work
    rafId = requestAnimationFrame(() => { rafId = 0; drawChart(); });
  }

  /* The 2 Hz chain: one request in flight, exponential backoff on errors, a slow probe while the gate is
     up, and nothing at all while the tab is hidden. */
  function nextStats(delay) {
    clearTimeout(state.statsTimer);
    state.statsDelay = delay;
    const gen = ++state.statsGen;               // the newest chain owns the timer from here on
    state.statsTimer = setTimeout(async () => {
      state.statsTimer = null;
      if (document.hidden) return;
      if (gen !== state.statsGen) return;       // W1: a save/resume replaced this chain — its sample is stale
      let result = "fail";
      try {
        result = await refreshStats();
      } catch {
        // U2: any throw (parse, paint, a caller bug) is one failed sample — never the end of the feed
        state.statsFails += 1;
        state.statsOk = false;
        result = "fail";
      }
      if (document.hidden) return;
      if (gen !== state.statsGen) return;       // a stale 401 must not push the new chain into the 30 s probe
      try {
        if (result !== "unauthorized") paintReach();
        if (result === "ok") startSystemTimer();   // a token accepted mid-session resumes the 10 s block too
      } catch {
        state.statsFails += 1;                  // a broken paint must not claim the data is live either
      } finally {
        // ALWAYS scheduled: a paint failure degrades to staleness, never to a dead 2 Hz feed
        nextStats(result === "unauthorized" ? SLOW_RETRY_MS
          : result === "ok" || result === "stale" ? STATS_MS
          : Math.min(STATS_MS * 2 ** state.statsFails, BACKOFF_MAX));
      }
    }, delay);
  }

  function startSystemTimer() {
    if (state.systemTimer) return;
    refreshSystem();
    state.systemTimer = setInterval(() => { if (!document.hidden) refreshSystem(); }, SYSTEM_MS);
  }

  function startLive() {
    if (authBlocked()) {                      // a wrong token must not hammer the worker
      nextStats(SLOW_RETRY_MS);
      return;
    }
    refreshStats().catch(() => {});           // one immediate sample on boot / on return, no catch-up burst
    startSystemTimer();
    nextStats(STATS_MS);
  }

  function stopLive() {
    clearInterval(state.systemTimer);
    clearTimeout(state.statsTimer);
    state.systemTimer = null;
    state.statsTimer = null;
  }

  /* ---------------- unreachable banner ---------------- */
  function setBanner(html) {
    const el = $("banner-msg");
    if (el.dataset.html === html) return;
    el.dataset.html = html;
    el.innerHTML = html;                      // only a locally formatted time, never server text
  }

  function paintReach() {
    const down = state.statsFails >= FAILS_TO_UNREACHABLE && !authBlocked();
    $("banner").hidden = !down;
    $("stack").classList.toggle("stale", down);
    if (down) {
      const at = fmtClock(state.lastGoodAt);
      setBanner(at
        ? `Can't reach the worker — showing values from <b>${at}</b>.`
        : "Can't reach the worker — no sample yet.");
      setText("banner-sub", `Retrying every ${fmtEvery(state.statsDelay)}.`);
      if (!state.wasDown) announce("Can't reach the worker. Showing the last known values.");
    } else if (state.wasDown) {
      announce("Live data restored.");
    }
    state.wasDown = down;
    paintLive();
    paintHealth();
  }

  $("retry-btn").addEventListener("click", () => {
    state.statsFails = 0;
    nextStats(0);
    refreshSystem({ force: true });
  });

  /* ---------------- tiles ---------------- */
  function liveRate() {
    const a = state.active;
    if (!a || a.phase === "loading") return null;   // a loading model has no rate to report
    const speed = num(a.speed);
    if (speed && speed > 0) return speed;
    const done = num(a.done_s);
    const elapsed = num(a.elapsed_s);
    if (done != null && elapsed != null && done > 0 && elapsed >= 0.5) return done / elapsed;
    return null;                                    // older worker without `speed`: say "transcribing", invent nothing
  }

  function setSub(id, text, live = false) {
    const el = $(id);
    if (el.textContent !== text) el.textContent = text;
    el.classList.toggle("live", live);
  }

  function paintThroughput(s) {
    const live = liveRate();
    const median = num(s.median_speed) || 0;
    $("t-throughput").classList.toggle("live-on", live != null);
    setText("kpi-speed", live != null ? live.toFixed(1) : median ? median.toFixed(1) : "—");
    if (live != null) {
      setSub("kpi-speed-sub", `live now · ${median ? `${median.toFixed(1)}× median` : "median pending"}`, true);
    } else if (state.active) {
      setSub("kpi-speed-sub", "loading model");
    } else {
      setSub("kpi-speed-sub", median ? "median of the last 7 finished" : "no finished jobs yet");
    }
  }

  function paintVram() {
    const g = state.statsGpu || state.sysGpu;
    const used = g ? num(g.vram_used_mb) : null;
    const total = g ? num(g.vram_total_mb) : null;
    const bar = $("kpi-vram-bar");
    if (used != null && total) {
      setText("kpi-vram", (used / 1024).toFixed(1));
      setText("kpi-vram-total", ` / ${(total / 1024).toFixed(1)} GB`);
      const width = `${Math.min(100, (used / total) * 100).toFixed(0)}%`;
      if (bar.style.width !== width) bar.style.width = width;
    } else {
      setText("kpi-vram", g ? "n/a" : "—");
      setText("kpi-vram-total", "");
      if (bar.style.width !== "0%") bar.style.width = "0%";
    }
  }

  function paintAudio(s) {
    const sec = num(s.audio_s_today) || 0;
    if (sec >= 3600) {
      setText("kpi-audio", `${Math.floor(sec / 3600)} h ${Math.round((sec % 3600) / 60)} m`);
      setText("kpi-audio-unit", "today");
    } else {
      setText("kpi-audio", (sec / 60).toFixed(1));
      setText("kpi-audio-unit", "min today");
    }
    setText("kpi-audio-sub", `${num(s.jobs_today) || 0} jobs · ${num(s.failed_today) || 0} failed`);
  }

  /* ---------------- chart frame ---------------- */
  /* One malformed entry (a `null`, a string, a missing speed) must not take the whole feed down: only
     real points are ever drawn or signed. */
  const isPoint = (p) => !!p && typeof p === "object" && num(p.speed) != null;

  function seriesSignature(s) {
    return (Array.isArray(s && s.series) ? s.series : [])
      .filter(isPoint)
      .map((p) => `${p.t}|${p.speed}|${p.audio_s}`).join("~");
  }

  /* Grow-only per session: a 0.5 s refresh must never rescale history into looking like change. */
  function growDomain(s, live) {
    let top = num(s.peak_speed) || 0;
    for (const p of state.series) top = Math.max(top, num(p.speed) || 0);
    if (live != null) top = Math.max(top, live);
    const want = Math.max(10, Math.ceil(top));
    if (want > state.yMax) {
      state.yMax = want;
      state.gridKey = "";
      state.drawKey = "";
    }
  }

  function setChip(el, text, kind) {
    if (el.dataset.text === text && el.dataset.kind === (kind || "")) return;
    el.dataset.text = text;
    el.dataset.kind = kind || "";
    el.className = "chip" + (kind ? " " + kind : "");
    el.replaceChildren(dotNode(), document.createTextNode(" " + text));
  }

  function paintChartFrame(s) {
    const series = state.series;
    const live = liveRate();
    const empty = series.length === 0;
    const showEmpty = empty && live == null;          // a running job with no history shows the live legend instead
    const card = $("chartcard");
    card.classList.toggle("is-empty", empty);         // no history: the compact card, with or without a live point
    $("chart-empty").hidden = !showEmpty;
    $("legend").hidden = showEmpty;

    const wrap = $("lg-main-wrap");
    if (live != null) {
      wrap.classList.add("lg-live");
      $("lg-sq").hidden = true;
      setText("lg-main", `${live.toFixed(1)}× live`);
    } else {
      wrap.classList.remove("lg-live");
      $("lg-sq").hidden = false;
      setText("lg-main", series.length ? `${(num(series[series.length - 1].speed) || 0).toFixed(1)}× latest` : "—");
    }
    // the window is always named: a finished-jobs value is never called "now"
    setText("lg-window", series.length
      ? `peak ${(num(s.peak_speed) || 0).toFixed(1)}× · last ${series.length} finished job${series.length === 1 ? "" : "s"}`
      : "no finished jobs yet");

    const chip = $("chart-state");
    chip.hidden = !state.active;
    if (state.active) {
      setChip(chip, state.active.phase === "loading" ? "loading model" : "transcribing",
        state.active.phase === "loading" ? "" : "ok");
    }
  }

  function paintChartAria(s) {
    const series = state.series;
    const last = series.length ? (num(series[series.length - 1].speed) || 0).toFixed(1) : null;
    const label = last
      ? `Processing speed of the last ${series.length} finished jobs; latest ${last}× realtime, peak ${(num(s.peak_speed) || 0).toFixed(1)}×`
      : "Processing speed; no finished jobs yet";
    const svg = $("chart");
    if (svg.getAttribute("aria-label") !== label) svg.setAttribute("aria-label", label);
  }

  /* ---------------- chart ---------------- */
  const PAD = { l: 34, r: 14, t: 12, b: 24 };

  function chartSize() {
    const box = $("chartbox");
    return { w: Math.round(box.clientWidth), h: Math.round(box.clientHeight) };
  }
  function yFor(v, h) {
    const max = state.yMax || 10;
    return PAD.t + (1 - v / max) * Math.max(1, h - PAD.t - PAD.b);
  }
  function xFor(i, n, live, w) {
    // while a job runs the live point owns the right edge, so the finished points stop one slot short
    const span = Math.max(1, live ? n : n - 1);
    return PAD.l + (i / span) * Math.max(1, w - PAD.l - PAD.r);
  }

  function finishedMarkup(series, hasLive, w, h) {
    const n = series.length;
    if (!n) return "";
    const pts = series.map((p, i) => `${xFor(i, n, hasLive, w).toFixed(1)} ${yFor(num(p.speed) || 0, h).toFixed(1)}`);
    const line = `M${pts.join(" L")}`;
    const edgeX = xFor(n - 1, n, hasLive, w).toFixed(1);
    const area = `${line} L${edgeX} ${h - PAD.b} L${PAD.l} ${h - PAD.b} Z`;
    const last = series[n - 1];
    return `<defs><linearGradient id="cg" x1="0" x2="0" y1="0" y2="1">`
      + `<stop offset="0" stop-color="var(--accent)" stop-opacity=".26"/>`
      + `<stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>`
      + `<path d="${area}" fill="url(#cg)"/>`
      + `<path d="${line}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`
      + `<circle cx="${xFor(n - 1, n, hasLive, w).toFixed(1)}" cy="${yFor(num(last.speed) || 0, h).toFixed(1)}" r="3.5" fill="var(--accent)"/>`;
  }

  function liveMarkup(series, live, w, h) {
    const x = w - PAD.r;
    const y = yFor(live, h);
    const n = series.length;
    const from = n
      ? `<path d="M${xFor(n - 1, n, true, w).toFixed(1)} ${yFor(num(series[n - 1].speed) || 0, h).toFixed(1)} `
        + `L${x.toFixed(1)} ${y.toFixed(1)}" stroke="var(--ok)" stroke-width="2" stroke-dasharray="3 4" fill="none" stroke-linecap="round"/>`
      : "";
    return `${from}<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="8" fill="var(--ok)" opacity=".16"/>`
      + `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" fill="var(--ok)"/>`;
  }

  function cursorMarkup(series, w, h) {
    const i = state.hover;
    if (i < 0 || i >= series.length) return "";
    const x = xFor(i, series.length, liveRate() != null, w);
    const y = yFor(num(series[i].speed) || 0, h);
    return `<line x1="${x.toFixed(1)}" y1="${PAD.t}" x2="${x.toFixed(1)}" y2="${h - PAD.b}" stroke="var(--border-strong)" stroke-width="1"/>`
      + `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="var(--surface)" stroke="var(--accent)" stroke-width="2"/>`;
  }

  function drawChart() {
    const svg = $("chart");
    const { w, h } = chartSize();
    if (!w || !h) return;                     // gate up / hidden tab: nothing to measure, nothing to draw

    const series = state.series;
    const live = liveRate();
    const silent = live == null;
    const key = [state.seriesSig, state.yMax, silent ? "" : live.toFixed(2), state.hover, w, h].join("|");
    if (key === state.drawKey) return;        // nothing changed: no DOM writes at all
    state.drawKey = key;

    const view = `0 0 ${w} ${h}`;
    if (svg.getAttribute("viewBox") !== view) svg.setAttribute("viewBox", view);

    const yMax = state.yMax || 10;
    const step = yMax > 40 ? 10 : 5;
    const emptyPlot = series.length === 0;      // no history: a blank plot behind the empty message
    const gridKey = `${yMax}|${w}|${h}|${emptyPlot ? "e" : "s"}`;
    if (gridKey !== state.gridKey) {
      state.gridKey = gridKey;
      let grid = "";
      for (let v = 0; !emptyPlot && v <= yMax + 0.001; v += step) {
        const y = yFor(v, h).toFixed(1);
        grid += `<line x1="${PAD.l}" y1="${y}" x2="${w - PAD.r}" y2="${y}" stroke="var(--border)" stroke-width="1"/>`
          + `<text x="${PAD.l - 8}" y="${(Number(y) + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
      }
      if (!emptyPlot) {
        grid += `<text x="${PAD.l}" y="${h - 6}" font-size="10" fill="var(--muted)">oldest</text>`
          + `<text x="${w - PAD.r}" y="${h - 6}" text-anchor="end" font-size="10" fill="var(--muted)">newest</text>`;
      }
      $("chart-grid").innerHTML = grid;
    }

    // the finished line is redrawn ONLY when its geometry really changed: the series, the box, the y-domain
    // (a 20× live sample grows it) or the live slot (live shifts finished points one slot left) — U3. No
    // interpolated or invented points, and no work at all while only the live number moves.
    const finishedKey = `${state.seriesSig}@${w}x${h}@${state.yMax}@${silent ? "idle" : "live"}`;
    if (state.finishedSig !== finishedKey) {
      state.finishedSig = finishedKey;
      $("chart-finished").innerHTML = finishedMarkup(series, !silent, w, h);
    }
    $("chart-live").innerHTML = silent || emptyPlot ? "" : liveMarkup(series, live, w, h);
    $("chart-cursor").innerHTML = cursorMarkup(series, w, h);
  }

  /* Hover and ←/→/Esc: the request log is gone, so the chart is where a single job's detail lives. */
  function showTip(index) {
    const series = state.series;
    if (!series.length) return;
    state.hover = Math.max(0, Math.min(series.length - 1, index));
    const p = series[state.hover];
    const { w, h } = chartSize();
    if (!w || !h) return;
    const x = xFor(state.hover, series.length, liveRate() != null, w);
    const y = yFor(num(p.speed) || 0, h);
    const tt = $("tt");
    tt.hidden = false;
    tt.innerHTML = `<b>${(num(p.speed) || 0).toFixed(1)}×</b> · ${fmtAudioDur(p.audio_s)} audio<br>`
      + `<span class="k">${fmtHM(p.t)} · ${esc(p.name || "—")}</span>`;
    tt.style.left = `${Math.max(90, Math.min(w - 90, x))}px`;
    tt.style.top = `${Math.max(6, y - 12)}px`;
    scheduleDraw();
  }

  function clearTip() {
    state.hover = -1;
    $("tt").hidden = true;
    scheduleDraw();
  }

  $("chartbox").addEventListener("mousemove", (e) => {
    const series = state.series;
    if (!series.length) return;
    const box = $("chartbox").getBoundingClientRect();
    const t = (e.clientX - box.left - PAD.l) / Math.max(1, box.width - PAD.l - PAD.r);
    showTip(Math.round(t * Math.max(0, series.length - 1)));
  });
  $("chartbox").addEventListener("mouseleave", clearTip);
  $("chartbox").addEventListener("focus", () => {
    if (state.series.length) showTip(state.series.length - 1);
  });
  $("chartbox").addEventListener("blur", () => { if (!$("tt").hidden) clearTip(); });
  $("chartbox").addEventListener("keydown", (e) => {
    const series = state.series;
    if (!series.length) return;
    if (e.key === "ArrowRight") { showTip(state.hover < 0 ? series.length - 1 : state.hover + 1); e.preventDefault(); }
    else if (e.key === "ArrowLeft") { showTip(state.hover < 0 ? series.length - 1 : state.hover - 1); e.preventDefault(); }
    else if (e.key === "Escape") { clearTip(); e.preventDefault(); }
  });

  /* ---------------- stats ---------------- */
  function paintStats(s) {
    if (!s || typeof s !== "object") return;            // a malformed body is not a reason to freeze the page
    state.gpuSampledAt = num(s.gpu_sampled_at);         // epoch seconds, or null on an older worker
    paintGpuFreshness();                                // before the change guard: the age must keep counting
    const series = Array.isArray(s.series) ? s.series.filter(isPoint) : [];
    const active = s.active && typeof s.active === "object" ? s.active : null;
    const sig = [
      s.jobs_today, s.audio_s_today, s.failed_today, s.median_speed, s.peak_speed,
      seriesSignature(s),
      active ? `${active.job_id}|${active.phase}|${active.speed}|${active.done_s}|${active.elapsed_s}` : "",
      s.gpu ? `${s.gpu.gpu}|${s.gpu.vram_used_mb}|${s.gpu.vram_total_mb}|${s.gpu.temp_c}|${s.gpu.util_pct}` : "nogpu",
    ].join("~");
    if (sig === state.statSig) return;        // unchanged payload: no DOM writes, no chart work
    state.statSig = sig;

    state.active = active;
    // U7: `/api/stats.gpu` is cache-only now and may be null until `/api/system` fills it — fall back to the
    // system block rather than keeping a stale one, and never invent a 0 °C / 0 GB.
    state.statsGpu = s.gpu && typeof s.gpu === "object" ? s.gpu : null;
    paintGpuFreshness();                        // a null ↔ block transition must show/hide the stale note at once

    const nextSeriesSig = seriesSignature(s);
    const seriesChanged = nextSeriesSig !== state.seriesSig;
    if (seriesChanged) {
      state.seriesSig = nextSeriesSig;
      state.series = series;
      if (state.hover >= series.length) clearTip();
    }

    paintThroughput(s);
    paintVram();
    paintAudio(s);
    paintChartFrame(s);
    growDomain(s, liveRate());
    if (seriesChanged) paintChartAria(s);
    scheduleDraw();
    paintHealth();

    // U5: one announcement per job (on the transition into transcribing), never once per integer crossing
    const live = liveRate();
    const jobKey = active ? String(active.job_id || "live") : "";
    if (!active) state.announcedJob = "";
    else if (live != null && jobKey !== state.announcedJob) {
      state.announcedJob = jobKey;
      announce(`Transcribing at ${Math.round(live)}× realtime.`);
    }
  }

  /* ---------------- system ---------------- */
  function paintSystem(s) {
    state.system = s;
    state.sysGpu = {
      gpu: s.gpu, vram_used_mb: s.vram_used_mb, vram_total_mb: s.vram_total_mb,
      vram_free_mb: s.vram_free_mb, util_pct: s.util_pct, temp_c: s.temp_c,
    };

    const chip = $("model-chip");
    if (s.model) {
      chip.hidden = authBlocked();
      setText("model-chip", `${s.model} · ${s.compute_type}`);
    }

    setText("hw-gpu", s.gpu || "—");
    setText("hw-free", fmtGB(s.vram_free_mb));
    setText("hw-util", num(s.util_pct) == null ? "—" : `${Math.round(num(s.util_pct))} %`);
    setText("hw-temp", fmtTemp(s.temp_c));
    setText("hw-model", s.model || "—");
    setText("hw-device", [s.device, s.compute_type].filter(Boolean).join(" · ") || "—");
    setText("hw-decode", `beam ${num(s.beam) ?? "—"} · VAD ${s.vad ? "on" : "off"}`);
    setText("hw-loaded", `${Array.isArray(s.loaded_models) ? s.loaded_models.length : 0} of ${num(s.max_loaded) ?? "—"}`);
    setText("hw-cap", num(s.max_upload_mb) == null ? "—" : `${num(s.max_upload_mb)} MB`);
    setText("hw-queue", `${num(s.queue) || 0} waiting`);
    setText("hw-uptime", fmtUptime(s.uptime_s));
    setText("hw-records", num(s.jobs_retained) ?? "—");
    setText("hw-idle", num(s.idle_unload_min) == null ? "—"
      : num(s.idle_unload_min) === 0 ? "off" : `after ${num(s.idle_unload_min)} min`);
    setText("hw-models", Array.isArray(s.models) ? String(s.models.length) : "—");

    paintVram();
    paintHealth();
  }

  /* ---------------- boot ---------------- */
  const host = location.hostname || "this worker";
  setText("rail-host", host);
  setText("top-host", host);
  setText("host-crumb", host);
  setText("gate-host", host);
  setText("endpoint", `${location.host}/v1`);
  for (const id of ["brand-link", "rail-app-link", "top-brand"]) $(id).href = appUrl();

  paintTokenState();
  paintAuth();
  startLive();

  window.addEventListener("resize", () => {
    state.drawKey = "";
    state.gridKey = "";
    scheduleDraw();
  });

  /* Pause all polling while the tab is hidden (and stop it when it goes away); resume with one immediate
     sample, never a catch-up burst. */
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      stopLive();
      setLive("paused");
      return;
    }
    startLive();
  });
  window.addEventListener("pagehide", stopLive);
  window.addEventListener("beforeunload", stopLive);
})();
