/**
 * #71-5 (approved 9 Nov): the default worker's details, opened inline under its row in the Workers list
 * (`Details ▾`). There is no separate Worker card any more. Six rows (Model, Memory, Queue, Unload when idle, Uptime,
 * Host) and `More details ▾` for the four technical ones (Runtime, Decoding, Limits, Model path).
 * Health describes the default worker, so only that row (never a cloud one) reports these details.
 */
import { useId, useState } from "react";
import { useStore } from "../api/store";
import type { WorkerInfo } from "../api/types";
import { CopyButton } from "./ExportBar";
import { IdleBlock } from "./IdleBlock";
import { idlePlace, idleMem } from "../lib/idle";
import { FALLBACK } from "../lib/constants";
import { engineOf, fmtGB, fmtLimit, fmtUptime, relTime } from "../lib/format";
import { hostLine, memoryView } from "../lib/health";

export function WorkerDetails({ worker: def }: { worker: WorkerInfo }) {
  const h = useStore((s) => s.health);
  const host = useStore((s) => s.host);
  const platform = host?.platform ?? "unknown";
  const w = h?.worker;
  const mem = memoryView(w, platform);
  const [more, setMore] = useState(false);
  const uid = useId();
  // An offline (or not yet read) worker has no model state: no fallback model pill and never "idle".
  const online = !!w && w.online !== false && h?.status !== "worker_offline" && h?.error !== "worker_offline";
  return (
    <div className="wdet">
      <dl className="kv">
        <dt>Model</dt>
        <dd>
          {/* What is on the GPU now; `loaded_model` is optional, so older backends fall back to `model`. */}
          {online ? (
            <>
              <span className="pill model">{w?.loaded_model ?? w?.model ?? FALLBACK.model} · {engineOf(w?.runtime)} · {w?.dtype ?? FALLBACK.dtype}</span>
              {w?.loaded_model === null && !w.model_loaded && <span className="sub">idle</span>}
            </>
          ) : (
            "—"
          )}
        </dd>
        <dt>{mem.kind === "vram" ? "GPU memory (VRAM)" : "Memory"}</dt>
        <dd className="block">
          {!w || mem.kind === null ? (
            "—"
          ) : mem.kind === "vram" ? (
            <>
              <span>{fmtGB(mem.used)} / {fmtGB(mem.total, 0)} GB VRAM{w.peak_mem_bytes ? ` · peak ${fmtGB(w.peak_mem_bytes)} GB` : ""}</span>
              <div className="bar wdet-bar" role="img" aria-label={`${fmtGB(mem.used)} of ${fmtGB(mem.total, 0)} GB VRAM`}><i style={{ width: `${mem.pct}%` }} /></div>
              <div className="sub">reported by the worker container{w.gpu_name ? ` · ${w.gpu_name}` : ""}</div>
            </>
          ) : w.model_loaded ? (
            <>
              <span>{fmtGB(w.active_mem_bytes)} / {fmtGB(w.total_mem_bytes, 0)} GB unified · peak {fmtGB(w.peak_mem_bytes)} GB</span>
              <div className="bar wdet-bar" role="img" aria-label={`${fmtGB(w.active_mem_bytes)} of ${fmtGB(w.total_mem_bytes, 0)} GB`}><i style={{ width: `${mem.pct}%` }} /></div>
            </>
          ) : (
            <span>
              {fmtGB(w.active_mem_bytes, 0)} / {fmtGB(w.total_mem_bytes, 0)} GB · loads again on the next job{w.peak_mem_bytes ? ` (${fmtGB(w.peak_mem_bytes)} GB)` : ""}
            </span>
          )}
        </dd>
        <dt>Queue</dt>
        <dd>{h ? `${h.queue.waiting} waiting${h.queue.running ? ` · ${h.queue.running} running` : ""}` : "—"}</dd>
        {/* MI · #64n/#64o: one select per kind of model, saved on change. */}
        <dt>Unload when idle</dt>
        <dd className="block">
          <IdleBlock
            workerId={def.id}
            place={idlePlace(def, platform)}
            mem={idleMem(def, platform)}
            fallback={<>{w?.idle_unload_min != null ? `after ${w.idle_unload_min} min idle` : "—"}{w?.last_used_at ? <span className="sub"> · last used {relTime(w.last_used_at)}</span> : null}</>}
          />
        </dd>
        <dt>Uptime</dt>
        <dd>{w && w.uptime_sec ? fmtUptime(w.uptime_sec) : "—"}</dd>
        <dt>Host</dt>
        {/* Joined from the parts that exist: an offline worker never reads "· ·" or "0 GB". */}
        <dd>{hostLine(w, host, platform, def)}</dd>
      </dl>
      <div className="sysfoot wdet-foot">
        <button type="button" className="sysdisc" aria-expanded={more} aria-controls={`${uid}-more`} onClick={() => setMore((m) => !m)}>
          More details <span aria-hidden="true">{more ? "▴" : "▾"}</span>
        </button>
        {!more && <span>runtime · decoding · limits · model path</span>}
      </div>
      <dl className="kv wdet-more" id={`${uid}-more`} hidden={!more}>
        <dt>Runtime</dt>
        <dd>{w?.runtime ?? FALLBACK.runtime}</dd>
        <dt>Decoding</dt>
        <dd>{h?.decoding ?? FALLBACK.decoding}</dd>
        <dt>Limits</dt>
        <dd>{fmtLimit(h?.limits.max_upload_mb ?? FALLBACK.maxUploadMb)} max per upload · one job at a time on the GPU</dd>
        <dt>Model path</dt>
        <dd className="wdet-path">
          <span className="path">{w?.model_path || "—"}</span>
          {w?.model_path && <CopyButton text={w.model_path} label="" ariaLabel="Copy model path" className="iconbtn" />}
        </dd>
      </dl>
    </div>
  );
}
