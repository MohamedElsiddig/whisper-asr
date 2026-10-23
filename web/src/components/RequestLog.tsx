import { useStore } from "../api/store";
import type { JobStatus } from "../api/types";
import { fmtAudio, fmtSpeed, fmtTimeHM } from "../lib/format";
import { hrefFor, navigate } from "../lib/router";

export const STATUS_TEXT: Record<JobStatus, string> = { done: "ok", failed: "failed", running: "running", queued: "queued", cancelled: "cancelled", fetching: "fetching" };

export function RequestLog({ current }: { current: string | null }) {
  const jobs = useStore((s) => s.jobs);
  const loaded = useStore((s) => s.jobsLoaded);
  const err = useStore((s) => s.jobsError);
  return (
    <section className="card log" aria-labelledby="h-log">
      <div className="ch"><h2 id="h-log">Request log</h2><span className="note">newest first</span></div>
      <div className="scroll lg4">
        <div className="r h" role="presentation">
          <span className="t">Time</span><span>File</span><span className="a">Audio</span><span className="s">Speed</span><span className="sr">Status</span>
        </div>
        {!loaded ? (
          <div className="inline-empty" aria-busy="true">Loading…</div>
        ) : err && !jobs.length ? (
          <div className="inline-empty" role="alert"><b>Couldn't load jobs</b>{err}</div>
        ) : !jobs.length ? (
          <div className="inline-empty"><b>No requests yet</b>Jobs from this page, the API and MCP show up here.</div>
        ) : (
          jobs.map((j) => (
            <button key={j.id} type="button" className="r" aria-current={j.id === current} onClick={() => navigate(hrefFor.job(j.id))} title={j.filename}>
              <span className="t">{fmtTimeHM(j.created_at)}</span>
              <span className="f"><span>{j.filename}</span></span>
              <span className="a">{fmtAudio(j.audio_sec)}</span>
              <span className="s">{j.status === "done" ? fmtSpeed(j.speed_x) : "—"}</span>
              <span className={`st s-${j.status}`} title={STATUS_TEXT[j.status]}><span className="sr">{STATUS_TEXT[j.status]}</span></span>
            </button>
          ))
        )}
      </div>
    </section>
  );
}
