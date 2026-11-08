/**
 * #60b (MU56, approved 2026-10-30): System → Machines & models → Worker → Models → **Voices · text-to-speech**.
 * One row per voice model from `GET /api/tts/models` (Paradee for English and Supertonic 3 for Arabic, both on this
 * machine's processor; Supertonic S5: LFM3-Audio is retired and a stale `lfm3` row is never listed):
 * download (pinned revision + sha256 checked by the app), progress + Cancel, a failed checksum, Remove. Removing a
 * model an **enabled** listener uses asks first ("This will stop Speak EN.", owner 30 Oct) and then sends `force=1`.
 */
import { useChange } from "../api/changes";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { VoiceModelRow } from "../api/types";
import { fmtProgressBytes } from "../lib/format";
import { diskSize as size, errInfo, languagesTag, voicesFor, voiceShort } from "../lib/wyoming";

const SPEED: Record<string, string> = {
  paradee: "CPU · ~14× realtime (Pi 5) · no GPU memory",
  supertonic: "this machine's processor · about 1 s for a short sentence · no GPU memory",
};

/** Only the voices of the languages the model speaks. */
const rowVoices = (m: VoiceModelRow) => [...new Set(m.languages.flatMap((l) => voicesFor(m, l)))];

function voicesLine(m: VoiceModelRow) {
  // Group by accent: "Heart (default), Puck · American English · Fable, Isabella · British English"
  const groups = new Map<string, { name: string; def: boolean }[]>();
  for (const v of rowVoices(m)) {
    const acc = (v.label || "").split(/\s+—\s+/)[0] || "";
    groups.set(acc, [...(groups.get(acc) ?? []), { name: voiceShort(v.name), def: v.default }]);
  }
  return [...groups.entries()].map(([acc, vs], i) => (
    <span key={acc}>
      {i > 0 && " · "}
      {vs.map((v, j) => (
        <span key={v.name}>{j > 0 && ", "}<b>{v.name}</b>{v.def && " (default)"}</span>
      ))}
      {acc && ` · ${acc}`}
    </span>
  ));
}

function VoiceRow({ m, onChange, anyDownloading }: { m: VoiceModelRow; onChange: () => void; anyDownloading: boolean }) {
  const [busy, setBusy] = useState<"" | "dl" | "cancel" | "rm">("");
  const [err, setErr] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<null | { inUse: string[] }>(null);
  const uid = useId();
  const rmBtn = useRef<HTMLButtonElement>(null);
  /** W-d: Cancel / Escape / a refused remove close the confirm and give focus back to Remove. */
  const closeRm = () => {
    setConfirm(null);
    setTimeout(() => rmBtn.current?.focus(), 0);
  };
  const run = async (k: "dl" | "cancel", fn: () => Promise<unknown>) => {
    setBusy(k);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(errInfo(e).text);
    } finally {
      setBusy("");
      onChange();
    }
  };
  const inUse = m.used_by.filter((u) => u.enabled).map((u) => u.name);
  async function remove(force: boolean) {
    setBusy("rm");
    setErr(null);
    try {
      await api.removeVoiceModel(m.id, force);
      setConfirm(null);
    } catch (e) {
      const i = errInfo(e);
      if (i.code === "model_in_use" && Array.isArray(i.body?.listeners)) {
        setConfirm({ inUse: i.body.listeners.map((l: { name: string }) => l.name) });
      } else {
        setErr(i.text);
        closeRm();
      }
    } finally {
      setBusy("");
      onChange();
    }
  }

  let status: React.ReactNode;
  let extra: React.ReactNode = null;
  if (m.state === "present") {
    status = (
      <>
        <span className="wsdot ok"><span className="dot" />installed</span>
        {m.used_by.map((u) => (
          <span className="tag" key={u.id} title={`Used by the ${u.name} listener${u.enabled ? "" : " (turned off)"}`}>
            used by {u.name}{!u.enabled && <span className="tts-off"> (off)</span>}
          </span>
        ))}
        <button type="button" className="btn sm ghost danger" disabled={busy === "rm"} aria-label={`Remove ${m.label} from disk`} ref={rmBtn} onClick={() => setConfirm({ inUse })}>Remove</button>
      </>
    );
  } else if (m.state === "downloading") {
    const total = m.download?.total || m.size_bytes || 0;
    const pct = total ? Math.min(100, Math.round(((m.download?.bytes ?? 0) / total) * 100)) : 0;
    status = (
      <>
        <span className="mdl" role="status" aria-live="polite">
          <span className="mdt mono">{total ? fmtProgressBytes(m.download?.bytes ?? 0, total, true) : "starting…"}</span>
          <span className="pbar" aria-label={`Downloading ${m.label}, ${pct}%`}><i style={{ width: `${pct}%` }} /></span>
        </span>
        <button type="button" className="btn sm ghost" disabled={busy === "cancel"} onClick={() => void run("cancel", () => api.cancelVoiceDownload(m.id))}>Cancel</button>
      </>
    );
  } else if (m.state === "failed") {
    status = <span className="wsdot bad"><span className="dot" />not used</span>;
    extra = (
      <div className="merr tts-err" role="alert">
        <span><b>{m.reason || m.download?.error || "The download failed."}</b>{/checksum|match/i.test(m.reason ?? m.download?.error ?? "") ? " It was deleted and isn't used." : ""}</span>
        <button type="button" className="btn sm" disabled={busy === "dl" || anyDownloading} onClick={() => void run("dl", () => api.downloadVoiceModel(m.id))}>Retry download</button>
      </div>
    );
  } else if (m.state === "unavailable") {
    status = (
      <span className="wsdot off" title={m.reason ?? undefined}>
        <span className="dot" />
        {m.reason === "host_offline" ? "worker offline" : "not available here"}
      </span>
    );
  } else {
    status = (
      <>
        <span className="wsdot off"><span className="dot" />not downloaded</span>
        <button type="button" className="btn sm" disabled={busy === "dl" || anyDownloading} title={anyDownloading ? "One download at a time" : undefined} onClick={() => void run("dl", () => api.downloadVoiceModel(m.id))}>
          {busy === "dl" ? "Starting…" : `Download${m.size_bytes ? ` · ${size(m.size_bytes)}` : ""}`}
        </button>
      </>
    );
  }
  const rev = m.revision ? m.revision.slice(0, 7) : null;
  return (
    <li className="mrow">
      <div className="mid">
        <code>{m.id}</code>
        <span className="mnm">{m.label}</span>
        <span className="ktag tts-lang">{languagesTag(m.languages)}</span>
      </div>
      <span className="msz">{size(m.size_bytes)}</span>
      <span className="mspd">
        {SPEED[m.engine] ?? (m.runs_on === "gpu" ? "GPU" : "CPU")}
        <small className="tts-lic">{[m.label, m.licence, rev ? `rev ${rev}` : null].filter(Boolean).join(" · ")}</small>
      </span>
      <span className="mst">{status}</span>
      {rowVoices(m).length > 0 && <div className="tts-vl">Voices: {voicesLine(m)}</div>}
      {extra}
      {confirm && (
        <div className="confirm mrm" role="alertdialog" aria-labelledby={`${uid}-c`} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); closeRm(); } }}>
          <p id={`${uid}-c`}>
            {confirm.inUse.length ? (
              <><b>This will stop {confirm.inUse.join(" and ")}.</b> Remove {m.label} from disk? The listener stays, turned off, until you download it again.</>
            ) : (
              <><b>Remove {m.label} from disk?</b> {m.size_bytes ? `Frees ${size(m.size_bytes)}. ` : ""}You can download it again at any time.</>
            )}
          </p>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={closeRm}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy === "rm"} onClick={() => void remove(confirm.inUse.length > 0)}>
              {busy === "rm" ? "Removing…" : confirm.inUse.length ? "Stop and remove" : "Remove"}
            </button>
          </div>
        </div>
      )}
      {err && <span className="merr" role="alert">{err}</span>}
    </li>
  );
}

export function VoiceModelsGroup() {
  const [data, setData] = useState<VoiceModelRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => void (alive.current = false);
  }, []);
  const load = useCallback(async () => {
    try {
      const r = await api.voiceModels();
      if (!alive.current) return;
      if (!r || !Array.isArray(r.models)) throw new Error("no voice models");
      setData(r.models);
      setFailed(false);
    } catch {
      if (alive.current) setFailed(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  // #69: a voice download started, finished, failed or was removed (here, in another tab or over the API).
  useChange("voices", load);
  const downloading = !!data?.some((m) => m.state === "downloading");
  useEffect(() => {
    if (!downloading) return;
    const t = setInterval(() => void load(), 1000);
    return () => clearInterval(t);
  }, [downloading, load]);
  if (failed && !data) return null; // an app without MT: nothing to show
  if (!data) return null;
  return (
    <div className="tts-g">
      <div className="mh2 tts-mh">
        <span className="micro" id="tts-vh">Voices · text-to-speech</span>
        <span className="fold">Paradee (English) and Supertonic 3 (Arabic) run inside the app on this machine's processor</span>
      </div>
      <ul className="mlist" aria-labelledby="tts-vh">
        {data.filter((m) => m.engine !== "lfm3").map((m) => <VoiceRow key={m.id} m={m} onChange={() => void load()} anyDownloading={downloading} />)}
      </ul>
      <p className="mnote">Checked against the pinned file after every download. Used by Speak listeners (System → Connections) and the API.</p>
    </div>
  );
}
