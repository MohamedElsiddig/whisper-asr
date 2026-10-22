import { useEffect, useRef } from "react";
import { useStore } from "../api/store";
import { FALLBACK } from "../lib/constants";
import { fmtGB, fmtLeft, fmtLimit, fmtTimeHM, fmtUptime, plural } from "../lib/format";
import { useDownloadLeft } from "../lib/modelState";
import { healthView } from "../lib/health";
import { useNow } from "../lib/useNow";

export function Kpis() {
  const h = useStore((s) => s.health);
  const err = useStore((s) => s.healthError);
  const st = useStore((s) => s.stats);
  const v = healthView(h, err);
  const dlLeft = useDownloadLeft();
  const w = h?.worker;
  const memPct = w && w.total_mem_bytes ? Math.min(100, (w.active_mem_bytes / w.total_mem_bytes) * 100) : 0;
  const med = st?.throughput.median_speed_x;
  const loaded = !!w?.model_loaded;
  return (
    <section className="kpis" aria-label="Status">
      <div className="card kpi">
        <div className="micro">Status</div>
        <div className="v"><b className={v.tone === "neutral" ? "idle" : v.tone}>{v.tile ?? v.label}</b></div>
        <div className="s" title={v.detail}>{v.hint ? <><code>{v.hint}</code> · {v.detail}</> : dlLeft != null ? `${v.detail.split(" · ")[0]} · ${fmtLeft(dlLeft)}` : v.detail}</div>
      </div>
      <div className="card kpi">
        <div className="micro">Throughput</div>
        <div className="v">
          <b>{med != null ? med.toFixed(1) : "—"}</b>
          <span>× realtime</span>
        </div>
        <div className="s">
          {!st ? "loading…" : med == null ? "no finished jobs yet" : `median over last ${plural(st.throughput.window_jobs, "job")}`}
        </div>
      </div>
      <div className="card kpi">
        <div className="micro">Model memory</div>
        <div className="v">
          <b className={w && !loaded ? "idle" : undefined}>{w ? fmtGB(w.active_mem_bytes) : "—"}</b>
          <span>/ {w ? fmtGB(w.total_mem_bytes, 0) : "—"} GB unified</span>
        </div>
        {w && !loaded ? (
          <div className="s">model unloaded · idle</div>
        ) : (
          <div className="bar" role="img" aria-label={w ? `${fmtGB(w.active_mem_bytes)} of ${fmtGB(w.total_mem_bytes, 0)} GB` : "memory unknown"}>
            <i style={{ width: `${memPct}%` }} />
          </div>
        )}
      </div>
      <div className="card kpi">
        <div className="micro">Audio processed</div>
        <div className="v">
          <b>{st ? (st.today.audio_sec / 60).toFixed(1) : "—"}</b>
          <span>min today</span>
        </div>
        <div className="s">{st ? `${plural(st.today.jobs, "job")} · ${st.today.failed} failed` : "loading…"}</div>
      </div>
    </section>
  );
}

/** Uptime that keeps ticking between health updates. */
function useTickingUptime(sec: number | undefined): number | undefined {
  const base = useRef<{ sec: number; at: number } | null>(null);
  useEffect(() => {
    base.current = sec == null ? null : { sec, at: Date.now() };
  }, [sec]);
  const now = useNow(30000);
  if (sec == null) return undefined;
  const b = base.current;
  return b ? b.sec + (now - b.at) / 1000 : sec;
}

export function RuntimeLine() {
  const h = useStore((s) => s.health);
  const jobs = useStore((s) => s.jobs);
  const loaded = useStore((s) => s.jobsLoaded);
  // Live count: queued jobs we hear about over SSE; health's count is the fallback.
  const queued = jobs.filter((j) => j.status === "queued").length;
  const waiting = loaded ? queued : h?.queue.waiting ?? 0;
  const up = useTickingUptime(h?.app.uptime_sec);
  return (
    <div className="runtime">
      <div className="grp">
        <span>{h?.worker.runtime ?? FALLBACK.runtime}</span>
        <span>{h?.decoding ?? FALLBACK.decoding}</span>
        <span aria-live="polite">queue {waiting} waiting</span>
        <span className="up">uptime {fmtUptime(up)}</span>
        {/* backend's restart_note is "worker restarted HH:MM", today only; last_restart_at is the fallback */}
        {h?.worker.restart_note ? <span>{h.worker.restart_note}</span> : h?.worker.last_restart_at && h.worker.restart_note === undefined ? <span title={h.worker.last_restart_at}>worker restarted {fmtTimeHM(h.worker.last_restart_at)}</span> : null}
      </div>
      <div className="right">{fmtLimit(h?.limits.max_upload_mb ?? FALLBACK.maxUploadMb)} max · one job at a time on the GPU</div>
    </div>
  );
}
