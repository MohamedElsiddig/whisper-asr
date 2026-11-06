/**
 * P6 (#67, approved 6 Nov): the small shared cloud pieces — the cloud icon, the `☁ cloud` badge, the amber privacy
 * note and the job chips. Spec: design/whisper-ui/mockups/p67-cloud.md ("Shared pieces"). The text carries the
 * meaning; colour is never the only signal.
 */
import type { Job } from "../api/types";
import { fmtCost, providerLabel } from "../lib/cloud";

export function CloudIcon({ className = "cl-ic" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M17.5 19H7a5 5 0 1 1 .9-9.92A6 6 0 0 1 19.4 11.1 4 4 0 0 1 17.5 19z" />
    </svg>
  );
}

export function CloudBadge() {
  return (
    <span className="ktag cloud">
      <CloudIcon />
      cloud
    </span>
  );
}

/** `Audio leaves this machine. It is sent to Groq (US) for transcription and billed to your key.` (+ an extra). */
export function PrivacyNote({ provider, region = "US", extra, className }: { provider: string; region?: string; extra?: React.ReactNode; className?: string }) {
  return (
    <div className={`cloud-note${className ? ` ${className}` : ""}`} role="note">
      <CloudIcon />
      <span>
        <b>Audio leaves this machine.</b> It is sent to {provider} ({region}) for transcription and billed to your key.
        {extra ? <> <span className="cl-m">{extra}</span></> : null}
      </span>
    </div>
  );
}

/** 67d1/67d2/67d4: `☁ Cloud · Groq` · `≈ $0.05 · estimate` · `timestamps approximate (±30 s)`. Null for a local job. */
export function CloudJobChips({ job, soFar = false }: { job: Job; soFar?: boolean }) {
  if (!job.cloud_provider) return null;
  const p = providerLabel(job.cloud_provider);
  // A failed job that sent nothing has no cost to show (67d3).
  const cost = job.status === "failed" && !job.cost_usd_est ? null : fmtCost(job.cost_usd_est);
  return (
    <>
      <span className="jchip cloud" title={`Audio was sent to ${p} (US) for transcription`}>
        <CloudIcon />
        Cloud · {p}
      </span>
      {cost && (
        <span className="jchip" title={`${p} list price × audio sent; the bill comes from ${p}`}>
          ≈ {cost}{soFar ? " so far" : ""} · estimate
        </span>
      )}
      {job.timestamps_approx && (
        <span className="jchip warn" title="This model returns text without times; each line is placed within about 30 seconds">
          timestamps approximate (±30 s)
        </span>
      )}
    </>
  );
}
