/* whisper-asr dashboard — vanilla, no build step, no dependencies. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const RTL = new Set(["ar", "he", "fa", "ur", "ps", "sd", "ug", "yi", "dv", "ku"]);
  const state = { jobId: null, job: null, timer: null, startedAt: 0, polling: null, rec: null, chunks: [] };

  /* ---------------- helpers ---------------- */
  const fmtDur = (s) => {
    if (s == null || isNaN(s)) return "—";
    const m = Math.floor(s / 60);
    const rest = (s - m * 60);
    return m > 0 ? `${m}:${rest.toFixed(1).padStart(4, "0")}` : `${rest.toFixed(1)}s`;
  };
  const fmtBytes = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.round(b / 1024)} KB`);
  const fmtClock = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  };
  const fmtUptime = (s) => {
    const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
    return h ? `${h} h ${String(m).padStart(2, "0")} m` : `${m} m`;
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let toastTimer;
  function toast(msg, bad = false) {
    const t = $("toast");
    t.textContent = msg;
    t.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.className = "toast" + (bad ? " bad" : "")), 3200);
  }

  /* ---------------- theme ---------------- */
  const saved = localStorage.getItem("asr-theme");
  document.body.classList.toggle("dark", saved ? saved === "dark" : true);
  $("theme-btn").addEventListener("click", () => {
    const dark = !document.body.classList.contains("dark");
    document.body.classList.toggle("dark", dark);
    localStorage.setItem("asr-theme", dark ? "dark" : "light");
    drawChart();
  });

  /* ---------------- routing ---------------- */
  const TITLES = {
    transcribe: ["Transcribe", "/ new"],
    history: ["History", "/ all jobs"],
    system: ["System", "/ runtime"],
  };
  function route() {
    const name = (location.hash.replace(/^#\/?/, "") || "transcribe").split("?")[0];
    const view = TITLES[name] ? name : "transcribe";
    for (const key of Object.keys(TITLES)) {
      const el = $("view-" + key);
      if (el) el.hidden = key !== view;
    }
    document.querySelectorAll(".nav a[data-route]").forEach((a) =>
      a.classList.toggle("on", a.dataset.route === view));
    $("page-title").textContent = TITLES[view][0];
    $("page-crumb").textContent = TITLES[view][1];
    if (view === "history") loadHistory();
    if (view === "system") loadSystem();
  }
  window.addEventListener("hashchange", route);

  /* ---------------- system + stats ---------------- */
  function paintSystem(s) {
    $("model-chip").textContent = `${s.model} · ${s.compute_type}`;
    $("rt-device").textContent = `${s.device} · ${s.compute_type}`;
    $("rt-beam").textContent = `beam ${s.beam} · VAD ${s.vad ? "on" : "off"}`;
    $("rt-queue").textContent = `queue ${s.queue} waiting`;
    $("rt-uptime").textContent = `uptime ${fmtUptime(s.uptime_s)}`;
    $("rt-limits").textContent = `${s.max_upload_mb} MB max · serialised on one GPU`;

    const up = s.status === "ok";
    const pill = $("health-pill");
    pill.className = "pill" + (up ? "" : " bad");
    pill.innerHTML = `<i class="dot"></i>${up ? (s.loaded ? "Healthy" : "Loading model") : "Unreachable"}` +
      (s.temp_c != null ? ` · ${s.temp_c} °C` : "");

    $("kpi-status").textContent = up ? "Healthy" : "Down";
    $("kpi-status").style.color = up ? "var(--ok)" : "var(--bad)";
    $("kpi-status-sub").textContent = `health ${s.status} · model ${s.loaded ? "loaded" : "loading"}`;

    if (s.vram_used_mb != null && s.vram_total_mb) {
      const gb = (s.vram_used_mb / 1024).toFixed(1);
      const tot = (s.vram_total_mb / 1024).toFixed(1);
      $("kpi-vram").textContent = gb;
      $("kpi-vram-total").textContent = ` / ${tot} GB`;
      $("kpi-vram-bar").style.width = `${Math.min(100, (s.vram_used_mb / s.vram_total_mb) * 100).toFixed(0)}%`;
    } else {
      $("kpi-vram").textContent = "n/a";
      $("kpi-vram-total").textContent = "";
      $("kpi-vram-bar").style.width = "0%";
    }

    $("sys-health").textContent = s.status;
    $("sys-loaded").textContent = s.loaded ? "yes" : "no";
    $("sys-uptime").textContent = fmtUptime(s.uptime_s);
    $("sys-queue").textContent = `${s.queue} waiting`;
    $("sys-records").textContent = s.jobs_retained;
    $("sys-model").textContent = s.model;
    $("sys-device").textContent = s.device;
    $("sys-compute").textContent = s.compute_type;
    $("sys-beam").textContent = s.beam;
    $("sys-vad").textContent = s.vad ? "on" : "off";
    $("sys-gpu").textContent = s.gpu || "n/a";
    $("sys-vram").textContent = s.vram_used_mb != null
      ? `${(s.vram_used_mb / 1024).toFixed(1)} / ${(s.vram_total_mb / 1024).toFixed(1)} GB` : "n/a";
    $("sys-util").textContent = s.util_pct != null ? `${s.util_pct} %` : "n/a";
    $("sys-temp").textContent = s.temp_c != null ? `${s.temp_c} °C` : "n/a";
    $("sys-cap").textContent = `${s.max_upload_mb} MB`;
  }

  async function loadSystem() {
    try {
      const r = await fetch("/api/system", { cache: "no-store" });
      if (!r.ok) throw new Error("HTTP " + r.status);
      paintSystem(await r.json());
    } catch {
      const pill = $("health-pill");
      pill.className = "pill bad";
      pill.innerHTML = '<i class="dot"></i>offline';
      $("kpi-status").textContent = "Offline";
      $("kpi-status").style.color = "var(--bad)";
      $("kpi-status-sub").textContent = "cannot reach the transcription service";
    }
  }

  let series = [];
  function paintStats(s) {
    $("kpi-speed").textContent = s.median_speed ? s.median_speed.toFixed(1) : "—";
    $("kpi-speed-sub").textContent = s.peak_speed ? `peak ${s.peak_speed.toFixed(1)}× · last 7 jobs` : "no completed runs yet";
    $("kpi-audio").textContent = (s.audio_s_today / 60).toFixed(1);
    $("kpi-audio-sub").textContent = `${s.jobs_today} jobs · ${s.failed_today} failed`;
    series = s.series || [];
    drawChart();
  }

  function drawChart() {
    const svg = $("chart");
    if (!svg) return;
    const speeds = series.map((p) => p.speed || 0);
    const W = 340, H = 92, PAD = 6;
    if (speeds.length === 0) {
      svg.innerHTML = `<line x1="0" y1="${H / 2}" x2="${W}" y2="${H / 2}" stroke="var(--border)" stroke-dasharray="4 4"/>`;
      $("chart-now").textContent = "—";
      $("chart-peak").textContent = "no runs recorded yet";
      return;
    }
    const max = Math.max(...speeds, 10);
    const min = 0;
    const x = (i) => (speeds.length === 1 ? W : (i / (speeds.length - 1)) * W);
    const y = (v) => H - PAD - ((v - min) / (max - min)) * (H - PAD * 2);
    const pts = speeds.map((v, i) => `${x(i).toFixed(1)} ${y(v).toFixed(1)}`);
    const line = `M${pts.join(" L")}`;
    const area = `${line} L${W} ${H} L0 ${H} Z`;
    const grid = [0.25, 0.5, 0.75].map((f) =>
      `<line x1="0" y1="${(H * f).toFixed(1)}" x2="${W}" y2="${(H * f).toFixed(1)}" stroke="var(--border)" stroke-width="1"/>`).join("");
    const last = speeds[speeds.length - 1];
    svg.innerHTML = `
      <defs><linearGradient id="cg" x1="0" x2="0" y1="0" y2="1">
        <stop offset="0" stop-color="var(--accent)" stop-opacity=".30"/>
        <stop offset="1" stop-color="var(--accent)" stop-opacity="0"/>
      </linearGradient></defs>
      ${grid}
      <path d="${area}" fill="url(#cg)"/>
      <path d="${line}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>
      <circle cx="${x(speeds.length - 1).toFixed(1)}" cy="${y(last).toFixed(1)}" r="3" fill="var(--accent)"/>`;
    $("chart-now").textContent = `${last.toFixed(1)}×`;
    $("chart-peak").textContent = `peak ${Math.max(...speeds).toFixed(1)}× · ${speeds.length} run${speeds.length === 1 ? "" : "s"}`;
  }

  /* ---------------- job lists ---------------- */
  function statusCell(j) {
    if (j.status === "done") return '<span class="st"><i class="dot"></i>ok</span>';
    if (j.status === "failed") return '<span class="st bad"><i class="dot"></i>fail</span>';
    return `<span class="st run"><i class="dot"></i>${esc(j.status)}</span>`;
  }

  async function loadLog() {
    try {
      const r = await fetch("/api/jobs?limit=8", { cache: "no-store" });
      const data = await r.json();
      const rows = data.jobs || [];
      if (!rows.length) {
        $("log-body").innerHTML = '<tr><td colspan="5" class="muted">no requests yet</td></tr>';
        return;
      }
      $("log-body").innerHTML = rows.slice(0, 8).map((j) => `
        <tr class="row" data-id="${j.id}">
          <td class="mono">${fmtClock(j.created_at)}</td>
          <td><div class="tname">${esc(j.filename)}${j.source === "api" ? '<span class="gl">api</span>' : ""}</div></td>
          <td class="num">${j.duration_s != null ? fmtDur(j.duration_s) : "—"}</td>
          <td class="speed">${j.speed != null ? j.speed.toFixed(1) + "×" : "—"}</td>
          <td>${statusCell(j)}</td>
        </tr>`).join("");
      $("log-body").querySelectorAll("tr.row").forEach((tr) =>
        tr.addEventListener("click", () => openJob(tr.dataset.id)));
    } catch {
      $("log-body").innerHTML = '<tr><td colspan="5" class="muted">service unreachable</td></tr>';
    }
  }

  async function loadHistory() {
    try {
      const r = await fetch("/api/jobs?limit=200", { cache: "no-store" });
      const data = await r.json();
      const rows = data.jobs || [];
      $("hist-count").textContent = `${data.total} recorded${data.total === 1 ? "" : "s"} · newest first`;
      if (!rows.length) {
        $("hist-body").innerHTML = '<tr><td colspan="7" class="muted">nothing recorded yet — transcribe something first</td></tr>';
        return;
      }
      $("hist-body").innerHTML = rows.map((j) => `
        <tr class="row" data-id="${j.id}">
          <td class="mono">${fmtClock(j.created_at)}</td>
          <td><div class="tname">${esc(j.filename)}${j.source === "api" ? '<span class="gl">api</span>' : ""}</div></td>
          <td class="num">${j.duration_s != null ? fmtDur(j.duration_s) : "—"}</td>
          <td class="num">${j.processing_s != null ? j.processing_s.toFixed(2) + "s" : "—"}</td>
          <td class="speed">${j.speed != null ? j.speed.toFixed(1) + "×" : "—"}</td>
          <td class="mono">${esc(j.language || "—")}</td>
          <td>${statusCell(j)}</td>
        </tr>`).join("");
      $("hist-body").querySelectorAll("tr.row").forEach((tr) =>
        tr.addEventListener("click", () => openJob(tr.dataset.id)));
    } catch {
      $("hist-body").innerHTML = '<tr><td colspan="7" class="muted">service unreachable</td></tr>';
    }
  }

  /* ---------------- result panel ---------------- */
  function setState(text, kind = "") {
    const c = $("res-state");
    c.className = "chip" + (kind ? " " + kind : "");
    c.textContent = text;
  }

  function paintJob(j) {
    state.job = j;
    $("res-name").textContent = j.filename;
    const bits = [];
    if (j.duration_s != null) bits.push(fmtDur(j.duration_s));
    if (j.language) bits.push(`${langName(j.language)} (${j.language})`);
    if (j.segment_count != null) bits.push(`${j.segment_count} segments`);
    bits.push(fmtBytes(j.bytes || 0));
    $("res-meta").textContent = bits.join(" · ");

    if (j.status === "queued") setState("queued", "accent");
    else if (j.status === "running") setState("transcribing", "accent");
    else if (j.status === "failed") setState("failed", "");
    else setState("done", "accent");

    $("st-audio").innerHTML = j.duration_s != null ? `${j.duration_s.toFixed(1)}<small>s</small>` : "—";
    $("st-processed").innerHTML = j.processing_s != null ? `${j.processing_s.toFixed(2)}<small>s</small>` : "—";
    $("st-speed").innerHTML = j.speed != null ? `${j.speed.toFixed(1)}<small>×</small>` : "—";
    $("st-lang").textContent = j.language || "—";
    $("st-segs").textContent = j.segment_count ?? "—";

    const done = j.status === "done";
    for (const id of ["copy-btn", "txt-btn", "srt-btn", "vtt-btn"]) $(id).disabled = !done;

    const t = $("transcript");
    const empty = $("empty-state");
    if (j.status === "failed") {
      empty.hidden = true;
      t.hidden = false;
      t.className = "transcript";
      t.textContent = j.error || "transcription failed";
    } else if (done && j.text) {
      empty.hidden = true;
      t.hidden = false;
      t.className = "transcript" + (RTL.has((j.language || "").toLowerCase()) ? " rtl" : "");
      t.textContent = j.text;
    } else if (j.status === "running" || j.status === "queued") {
      empty.hidden = true;
      t.hidden = false;
      t.className = "transcript";
      t.textContent = state.startedAt ? `working… ${((Date.now() - state.startedAt) / 1000).toFixed(1)}s` : "queued…";
    } else {
      empty.hidden = false;
      t.hidden = true;
    }
  }

  function langName(code) {
    try { return new Intl.DisplayNames(["en"], { type: "language" }).of(code) || code; }
    catch { return code; }
  }

  function stopTimers() {
    clearInterval(state.polling);
    clearInterval(state.timer);
    state.polling = state.timer = null;
  }

  function pollJob(id) {
    stopTimers();
    state.startedAt = Date.now();
    state.timer = setInterval(() => {
      if (state.job && (state.job.status === "running" || state.job.status === "queued")) paintJob(state.job);
    }, 200);
    state.polling = setInterval(async () => {
      try {
        const r = await fetch(`/api/jobs/${id}`, { cache: "no-store" });
        if (!r.ok) return;
        const j = await r.json();
        paintJob(j);
        if (j.status === "done" || j.status === "failed") {
          stopTimers();
          if (j.status === "done") toast(`done · ${j.speed}× realtime`);
          else toast(j.error || "transcription failed", true);
          loadLog(); loadStats(); loadSystem();
          if (location.hash.includes("history")) loadHistory();
        }
      } catch { /* keep polling */ }
    }, 700);
  }

  async function openJob(id) {
    try {
      const r = await fetch(`/api/jobs/${id}`, { cache: "no-store" });
      if (!r.ok) { toast("job not found", true); return; }
      const j = await r.json();
      if (location.hash.includes("history")) location.hash = "#/transcribe";
      paintJob(j);
      if (j.status === "queued" || j.status === "running") pollJob(id);
      else stopTimers();
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch { toast("cannot load job", true); }
  }

  /* ---------------- upload ---------------- */
  async function upload(file) {
    if (!file) return;
    const cap = 200 * 1024 * 1024;
    if (file.size > cap) { toast("file is larger than 200 MB", true); return; }

    setState("uploading", "accent");
    $("res-name").textContent = file.name;
    $("res-meta").textContent = `${fmtBytes(file.size)} · uploading`;
    $("empty-state").hidden = true;
    const t = $("transcript");
    t.hidden = false; t.className = "transcript"; t.textContent = "uploading…";

    const fd = new FormData();
    fd.append("file", file);
    fd.append("language", "");
    try {
      const r = await fetch("/api/jobs", { method: "POST", body: fd });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${r.status}`);
      }
      const job = await r.json();
      state.jobId = job.id;
      paintJob(job);
      pollJob(job.id);
      loadLog();
    } catch (e) {
      setState("failed");
      t.textContent = String(e.message || e);
      toast("upload failed: " + (e.message || e), true);
    }
  }

  const dz = $("dropzone");
  const input = $("file-input");
  $("pick-btn").addEventListener("click", () => input.click());
  input.addEventListener("change", () => { upload(input.files[0]); input.value = ""; });
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", (e) => {
    const f = e.dataTransfer?.files?.[0];
    if (f) upload(f);
  });
  window.addEventListener("paste", (e) => {
    const f = [...(e.clipboardData?.files || [])][0];
    if (f) upload(f);
  });

  /* ---------------- microphone ---------------- */
  $("rec-btn").addEventListener("click", async () => {
    if (state.rec) {
      state.rec.stop();
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) { toast("this browser has no microphone API", true); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      state.rec = rec;
      state.chunks = [];
      rec.ondataavailable = (e) => { if (e.data.size) state.chunks.push(e.data); };
      rec.onstop = () => {
        stream.getTracks().forEach((tr) => tr.stop());
        const blob = new Blob(state.chunks, { type: rec.mimeType || "audio/webm" });
        const ext = (rec.mimeType || "audio/webm").includes("ogg") ? "ogg" : "webm";
        state.rec = null;
        $("rec-label").textContent = "Record";
        upload(new File([blob], `recording-${Date.now()}.${ext}`, { type: blob.type }));
      };
      rec.start();
      $("rec-label").textContent = "Stop";
      $("drop-hint").textContent = "recording… click Stop when you are done";
      rec.addEventListener("stop", () => { $("drop-hint").textContent = "transcribes on the 4070 — audio is deleted afterwards"; });
    } catch (e) {
      toast("microphone refused: " + (e.message || e), true);
    }
  });

  /* ---------------- exports ---------------- */
  $("new-btn").addEventListener("click", () => {
    stopTimers();
    state.job = null;
    $("res-name").textContent = "No file yet";
    $("res-meta").textContent = "drop a recording or pick a file to begin";
    $("empty-state").hidden = false;
    $("transcript").hidden = true;
    $("transcript").textContent = "";
    for (const id of ["st-audio", "st-processed", "st-speed", "st-lang", "st-segs"]) $(id).textContent = "—";
    for (const id of ["copy-btn", "txt-btn", "srt-btn", "vtt-btn"]) $(id).disabled = true;
    setState("idle");
  });

  $("copy-btn").addEventListener("click", async () => {
    if (!state.job?.text) return;
    try { await navigator.clipboard.writeText(state.job.text); toast("transcript copied"); }
    catch { toast("clipboard blocked by the browser", true); }
  });

  function download(fmt) {
    if (!state.job) return;
    const url = `/api/jobs/${state.job.id}/export?fmt=${fmt}`;
    const a = document.createElement("a");
    a.href = url;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  $("txt-btn").addEventListener("click", () => download("txt"));
  $("srt-btn").addEventListener("click", () => download("srt"));
  $("vtt-btn").addEventListener("click", () => download("vtt"));

  /* ---------------- boot ---------------- */
  async function loadStats() {
    try {
      const r = await fetch("/api/stats", { cache: "no-store" });
      if (r.ok) paintStats(await r.json());
    } catch { /* the status pill already reports this */ }
  }

  $("endpoint").textContent = `${location.host}/v1`;
  route();
  loadSystem(); loadStats(); loadLog();
  setInterval(loadSystem, 5000);
  setInterval(loadStats, 5000);
  setInterval(() => { if (!state.job || state.job.status === "done" || state.job.status === "failed") loadLog(); }, 10000);
})();
