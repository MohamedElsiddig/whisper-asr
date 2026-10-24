import { useEffect, useState } from "react";

import type { Job } from "../api/types";
import { useStore } from "../api/store";
import { plural } from "../lib/format";

const W = 300, H = 86, TOP = 14, BOT = 78;

/** Live throughput of the running job: audio covered so far ÷ wall-clock time so far.
 *  `progress` is 0–1 of the audio, so this is the same ×realtime unit as the finished jobs.
 *  Returns null until the first progress tick (or when the clock is unusable). */
export function liveSpeed(job: Job | undefined, now: number): number | null {
  if (!job || job.status !== "running" || !job.started_at || !job.audio_sec || job.progress <= 0) return null;
  const elapsed = (now - Date.parse(job.started_at)) / 1000;
  if (!Number.isFinite(elapsed) || elapsed < 0.5) return null;
  return (job.progress * job.audio_sec) / elapsed;
}

export function SpeedChart() {
  const stats = useStore((s) => s.stats);
  const jobs = useStore((s) => s.jobs);
  const running = jobs.find((j) => j.status === "running");
  const runningId = running?.id;
  const [, tick] = useState(0);
  useEffect(() => {
    if (!runningId) return;
    const id = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(id);
  }, [runningId]);
  const live = liveSpeed(running, Date.now());
  const pts = stats?.speed_series ?? [];
  const vals = pts.map((p) => p.speed_x);
  const max = Math.max(1, ...vals);
  const ymax = Math.ceil((max * 1.1) / 5) * 5;
  const y = (v: number) => BOT - (v / ymax) * (BOT - TOP);
  const x = (i: number) => (pts.length <= 1 ? W : (i / (pts.length - 1)) * W);
  const line = pts.length === 1 ? `M0 ${y(vals[0])} L${W} ${y(vals[0])}` : vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");
  const last = vals[vals.length - 1];
  return (
    <section className="card speedcard" aria-labelledby="h-speed">
      <div className="ch"><h2 id="h-speed">Processing speed</h2><span className="note">× realtime</span></div>
      {!stats ? (
        <div className="chart-empty" aria-busy="true">Loading…</div>
      ) : pts.length === 0 ? (
        <div className="chart-empty">
          {running ? (
            <span><span style={{ color: "var(--green)" }}>●</span>{" "}
              {live ? `${live.toFixed(1)}× live` : "Transcribing…"}<br />
              Live rate while the first job runs.
            </span>
          ) : (
            <span>No finished jobs yet.<br />Speed shows here after the first transcript.</span>
          )}
        </div>
      ) : (
        <>
          <div className="chart">
            <div style={{ position: "relative", height: 81 }}>
              <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Processing speed of the last ${plural(pts.length, "job")}, latest ${last.toFixed(1)}× realtime`}>
                <defs>
                  <linearGradient id="spd-g" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0" stopColor="var(--primary)" stopOpacity=".22" />
                    <stop offset="1" stopColor="var(--primary)" stopOpacity="0" />
                  </linearGradient>
                </defs>
                <line x1="0" x2={W} y1="14" y2="14" stroke="var(--row)" vectorEffect="non-scaling-stroke" />
                <line x1="0" x2={W} y1="44" y2="44" stroke="var(--row)" vectorEffect="non-scaling-stroke" />
                <path d={`${line} L${W} ${H} L0 ${H}Z`} fill="url(#spd-g)" />
                <path d={line} fill="none" stroke="var(--primary)" strokeWidth="1.8" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
              </svg>
              <span className="endpt" style={{ left: "100%", top: `${(y(last) / H) * 100}%` }} aria-hidden="true" />
            </div>
          </div>
          <div className="legend">
            {running ? (
              <span title={`${running.filename} · ${Math.round(running.progress * 100)}%`}>
                <span style={{ color: "var(--green)" }}>●</span>{" "}
                {live ? `${live.toFixed(1)}× live` : "live · starting…"}
              </span>
            ) : (
              <span><span className="sq" />{last.toFixed(1)}× latest</span>
            )}
            <span>peak {max.toFixed(1)}× · last {plural(pts.length, "finished job")}</span>
          </div>
        </>
      )}
    </section>
  );
}
