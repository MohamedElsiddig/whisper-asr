import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { setAuthRequired, setSettings, useStore } from "../api/store";
import { CopyButton } from "../components/ExportBar";
import { ProvidersCard } from "../components/ProvidersCard";
import { SaveButton } from "../components/Buttons";
import { PromptsCard } from "../components/PromptsCard";
import { ChangedElsewhere, ElsewhereChip } from "../components/ChangedElsewhere";
import { PanelActive } from "../api/changes";
import { RELOADED_TEXT, useRemoteDraft } from "../lib/remoteDraft";
import { SectionTabs, type SectionTab } from "../components/SectionTabs";
import { WorkersCard } from "../components/Workers";
import { ModelsSection, SetupBanner } from "../components/Models";
import { ThisMachineCard } from "../components/ThisMachine";
import { HistoryBlock } from "../components/HistoryBlock";
import { DictationCard } from "../components/DictationCard";
import { VocabularyCard } from "../components/Vocabulary";
import { CleanUpCard, TextModelCard } from "../components/TextModel";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { ApiKeysCard } from "../components/ApiKeys";
import { IdleBlock, useWorkerIdle } from "../components/IdleBlock";
import { idlePlace, idleMem, pointerSummary } from "../lib/idle";
import { setupMissing, shownWorkers } from "../lib/models";
import { isSystemSection, isSystemTab, SYSTEM_SECTIONS, type SystemSection, type SystemTab } from "../lib/router";
import { scrollPageTop } from "../lib/scroll";
import { API_BASE, FALLBACK } from "../lib/constants";
import { deletionSummary, engineOf, fmtGB, fmtLimit, fmtUptime, relTime } from "../lib/format";
import { memoryView } from "../lib/health";
import { fmtDb, QUIET_HINT, quietNumbers } from "../lib/quiet";
import { hoursLabel, sizeLabel } from "../lib/link";
import type { QuietMode, Settings } from "../api/types";

export function WorkerCard() {
  const h = useStore((s) => s.health);
  const host = useStore((s) => s.host);
  const platform = host?.platform ?? "unknown";
  const linux = platform === "linux";
  const w = h?.worker;
  const online = !!w?.online && h?.status !== "worker_offline";
  const mem = memoryView(w, platform);
  const workers = useStore((s) => s.workers);
  const def = workers?.find((x) => x.is_default) ?? null;
  return (
    <section className="card" aria-labelledby="h-worker">
      <div className="ch">
        <h2 id="h-worker">Worker</h2>
        <span className="note left">{linux ? "CUDA worker on this machine" : "native MLX on this Mac"}</span>
        <span className="end">
          {!h ? (
            <span className="pill neutral"><span className="dot" />checking…</span>
          ) : setupMissing(h) ? (
            <span className="pill warn"><span className="dot" />not set up</span>
          ) : !online ? (
            <span className="pill bad"><span className="dot" />Offline<span className="hint">· {linux ? "start the GPU worker" : "run: make up"}</span></span>
          ) : w?.model_loaded ? (
            <span className="pill ok"><span className="dot" />Running · model loaded</span>
          ) : (
            <span className="pill idle"><span className="dot" />model unloaded · idle</span>
          )}
        </span>
      </div>
      <dl className="kv">
        <dt>Host</dt>
        <dd>{linux ? `this machine · ${w?.device ?? "cuda"}` : <>this Mac · {w?.device ?? `Apple ${FALLBACK.device}`}{w ? ` · ${fmtGB(w.total_mem_bytes, 0)} GB unified` : ""}</>}</dd>
        <dt>Runtime</dt>
        <dd>{w?.runtime ?? FALLBACK.runtime}</dd>
        <dt>Model</dt>
        <dd>
          {/* What is on the GPU now; `loaded_model` is optional, so older backends fall back to `model`. */}
          <span className="pill model">{w?.loaded_model ?? w?.model ?? FALLBACK.model} · {engineOf(w?.runtime)} · {w?.dtype ?? FALLBACK.dtype}</span>
          {w?.loaded_model === null && !w.model_loaded && <span className="sub">idle</span>}
        </dd>
        <dt>Model path</dt>
        <dd style={{ flexWrap: "nowrap" }}>
          <span className="path">{w?.model_path || "—"}</span>
          {w?.model_path && <CopyButton text={w.model_path} label="" ariaLabel="Copy model path" className="iconbtn" />}
        </dd>
        <dt>{mem.kind === "vram" ? "GPU memory (VRAM)" : "Model memory"}</dt>
        <dd className="block">
          {!w || mem.kind === null ? (
            "—"
          ) : mem.kind === "vram" ? (
            <>
              <span>{fmtGB(mem.used)} / {fmtGB(mem.total, 0)} GB VRAM{w.peak_mem_bytes ? ` · peak ${fmtGB(w.peak_mem_bytes)} GB` : ""}</span>
              <div className="bar" style={{ maxWidth: 320, marginTop: 6 }} role="img" aria-label={`${fmtGB(mem.used)} of ${fmtGB(mem.total, 0)} GB VRAM`}><i style={{ width: `${mem.pct}%` }} /></div>
              <div className="sub">reported by the worker container{w.gpu_name ? ` · ${w.gpu_name}` : ""}</div>
            </>
          ) : w.model_loaded ? (
            <>
              <span>{fmtGB(w.active_mem_bytes)} / {fmtGB(w.total_mem_bytes, 0)} GB unified · peak {fmtGB(w.peak_mem_bytes)} GB</span>
              <div className="bar" style={{ maxWidth: 320, marginTop: 6 }} role="img" aria-label={`${fmtGB(w.active_mem_bytes)} of ${fmtGB(w.total_mem_bytes, 0)} GB`}><i style={{ width: `${mem.pct}%` }} /></div>
            </>
          ) : (
            <span>
              {fmtGB(w.active_mem_bytes, 0)} / {fmtGB(w.total_mem_bytes, 0)} GB · loads again on the next job{w.peak_mem_bytes ? ` (${fmtGB(w.peak_mem_bytes)} GB)` : ""}
            </span>
          )}
        </dd>
        <dt>Decoding</dt>
        <dd>{h?.decoding ?? FALLBACK.decoding}</dd>
        <dt>Limits</dt>
        <dd>{fmtLimit(h?.limits.max_upload_mb ?? FALLBACK.maxUploadMb)} max per upload · one job at a time on the GPU</dd>
        <dt>Queue</dt>
        <dd>{h ? `${h.queue.waiting} waiting${h.queue.running ? ` · ${h.queue.running} running` : ""}` : "—"}</dd>
        {/* MI · #64n/#64o: the read-only "Idle unload" row became one select per kind of model, saved on change. */}
        <dt>Unload when idle</dt>
        <dd className="block">
          {def ? (
            <IdleBlock
              workerId={def.id}
              place={idlePlace(def, platform)}
              mem={idleMem(def, platform)}
              fallback={<>{w?.idle_unload_min != null ? `after ${w.idle_unload_min} min idle` : "—"}{w?.last_used_at ? <span className="sub"> · last used {relTime(w.last_used_at)}</span> : null}</>}
            />
          ) : (
            <span className="sub">{workers === null ? "reading the worker…" : "—"}</span>
          )}
        </dd>
        <dt>Uptime</dt>
        <dd>{w ? fmtUptime(w.uptime_sec) : "—"}</dd>
      </dl>
      <ModelsSection />
    </section>
  );
}

function ContainersCard() {
  const h = useStore((s) => s.health);
  const linux = useStore((s) => s.host)?.platform === "linux";
  const err = useStore((s) => s.healthError);
  const port = (() => {
    try {
      return new URL(API_BASE).port || "80";
    } catch {
      return "9000";
    }
  })();
  return (
    <section className="card" aria-labelledby="h-cont">
      <div className="ch"><h2 id="h-cont">Containers</h2><span className="note left">docker compose</span></div>
      <div className="tw">
        <table className="dt" style={{ minWidth: 480 }}>
          <thead><tr><th>Name</th><th>Role</th><th>Status</th><th>Version</th><th className="num">Uptime</th></tr></thead>
          <tbody>
            <tr>
              <td><b>app</b></td>
              <td>web UI + API on :{port}</td>
              <td>
                {h ? <span className="status ok"><span className="dot" />running</span> : err ? <span className="status fail"><span className="dot" />unreachable</span> : <span className="status wait"><span className="dot" />checking</span>}
              </td>
              <td className="mono">{h?.app.version ?? "—"}</td>
              <td className="num mono">{h ? fmtUptime(h.app.uptime_sec) : "—"}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div className="hint top">{linux
        ? <>The worker runs in its own container (<code>worker/cuda</code>) and uses the NVIDIA GPU. Job history is SQLite in the <code>whisper-data</code> volume.</>
        : <>The worker runs outside Docker so it can use the Metal GPU. Job history is SQLite in the <code>whisper-data</code> volume.</>}</div>
    </section>
  );
}

type RetKey = "audio_retention_days" | "transcript_retention_days" | "document_retention_days";
const RET_ROWS: { key: RetKey; label: string; note?: string }[] = [
  { key: "audio_retention_days", label: "Audio", note: "0 = delete right after transcription" },
  { key: "transcript_retention_days", label: "Transcripts", note: "deletes the whole job" },
  { key: "document_retention_days", label: "Documents", note: "app copies only" },
];
interface Draft { days: string; never: boolean }
const toDraft = (v: number | null): Draft => ({ days: v == null ? "" : String(v), never: v == null });
const fromDraft = (d: Draft): number | null => (d.never ? null : Number(d.days));
const badDays = (d: Draft) => !d.never && (d.days === "" || !Number.isInteger(Number(d.days)) || Number(d.days) < 0 || Number(d.days) > 36500);
/** A window shrinks when Never becomes a number, or the number goes down. */
export const lowers = (oldV: number | null, newV: number | null) => newV != null && (oldV == null || newV < oldV);

/** #69a: the Settings card's fields, named in the "Changed elsewhere" note (RET_ROWS labels + the row labels). */
const SET_FIELDS = {
  audio_retention_days: "Audio",
  transcript_retention_days: "Transcripts",
  document_retention_days: "Documents",
  filler_filter: "Filler filter",
  quiet_boost: "Quiet speech",
  import_enabled: "Link import",
  live_default: "Live transcript",
  live_latency: "Live latency",
} as const;

/** The other value, as the row would show it (`Elsewhere: 30 days`). */
function settingValueText(k: keyof typeof SET_FIELDS, v: unknown): string {
  switch (k) {
    case "audio_retention_days":
    case "transcript_retention_days":
    case "document_retention_days":
      return v == null ? "Never" : `${v} days`;
    case "quiet_boost":
      return ({ auto: "Auto", off: "Off", always: "Always" } as Record<string, string>)[String(v ?? "auto")] ?? String(v);
    case "live_latency":
      return ({ faster: "Faster", balanced: "Balanced", accurate: "Accurate" } as Record<string, string>)[String(v ?? "balanced")] ?? String(v);
    case "filler_filter":
    case "import_enabled":
      return v === false ? "Off" : "On";
    case "live_default":
      return v === true ? "On" : "Off";
  }
}

/** Mirrors the backend's rules for a new access password; the message never repeats the secret. */
export function passwordError(pw: string, repeat: string): string | null {
  if (pw !== pw.trim()) return "The password can't start or end with a space.";
  if (pw.length < 8 || pw.length > 200) return "Use 8–200 characters.";
  if (pw !== repeat) return "The passwords don't match.";
  return null;
}

/** Tabs served on loopback stay open after the password is set (the backend exempts loopback). */
const onLoopback = /^(localhost|127(\.\d{1,3}){3}|\[?::1\]?)$/i.test(window.location.hostname);
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * Settings → Access: the optional HTTP Basic password for the whole app. Its own buttons and messages,
 * separate from the retention form above; the secret only ever lives in this component's state.
 */
export function AccessBlock() {
  const s = useStore((x) => x.settings);
  const [pw, setPw] = useState("");
  const [repeat, setRepeat] = useState("");
  const [err, setErr] = useState("");
  const [editing, setEditing] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [notice, setNotice] = useState<{ text: string; reload: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!s) return null;
  const on = s.access_password_set === true;
  const showFields = !on || editing;
  const clear = () => {
    setPw("");
    setRepeat("");
  };

  async function savePassword(e: React.FormEvent) {
    e.preventDefault();
    const bad = passwordError(pw, repeat);
    if (bad) return setErr(bad);
    setBusy(true);
    setErr("");
    try {
      setSettings(await api.saveSettings({ access_password: pw }));
      clear();
      setEditing(false);
      setNotice({
        text: "Saved — reload to sign in. Check it from another device to test the network.",
        reload: true,
      });
      // On the LAN this tab's next requests 401 until the browser prompts. On loopback nothing changes.
      if (!onLoopback) setAuthRequired(true);
    } catch (e2) {
      setErr(errText(e2));
    } finally {
      setBusy(false);
    }
  }

  async function removePassword() {
    setBusy(true);
    setErr("");
    try {
      setSettings(await api.saveSettings({ access_password_clear: true }));
      clear();
      setEditing(false);
      setConfirmRemove(false);
      setNotice({ text: "Removed — the app is open on the LAN again.", reload: false });
      setAuthRequired(false);
    } catch (e2) {
      setErr(errText(e2));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="access">
      <div className="subh kvh">Access</div>
      <form onSubmit={savePassword} noValidate>
        <dl className="kv">
          <dt>Network password</dt>
          <dd>
            {on ? (
              <>
                <span className="pill ok"><span className="dot" aria-hidden="true" />On — required on the network</span>
                {!editing && (
                  <>
                    <button type="button" className="btn sm" disabled={busy} onClick={() => { setEditing(true); setErr(""); setNotice(null); }}>Change password</button>
                    <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => { setConfirmRemove(true); setErr(""); setNotice(null); }}>Remove password</button>
                  </>
                )}
              </>
            ) : (
              <span className="sub">Off — anyone who can reach this app can use it.</span>
            )}
          </dd>
          {showFields && (
            <>
              <dt><label htmlFor="set-access-pw">Password</label></dt>
              <dd>
                <span className="field">
                  <input id="set-access-pw" type="password" value={pw} autoComplete="new-password" spellCheck={false}
                    aria-invalid={!!err} aria-describedby="set-access-hint"
                    onChange={(e) => { setPw(e.target.value); setErr(""); }} />
                </span>
                <span id="set-access-hint" className="sub">Required on the network. Leave unset to keep the app open on the LAN.</span>
              </dd>
              <dt><label htmlFor="set-access-pw2">Repeat password</label></dt>
              <dd>
                <span className="field">
                  <input id="set-access-pw2" type="password" value={repeat} autoComplete="new-password" spellCheck={false}
                    aria-invalid={!!err} onChange={(e) => { setRepeat(e.target.value); setErr(""); }} />
                </span>
                <button type="submit" className="btn sm primary" disabled={busy}>{busy ? "Saving…" : on ? "Save password" : "Set password"}</button>
                {on && <button type="button" className="btn sm" disabled={busy} onClick={() => { setEditing(false); clear(); setErr(""); }}>Cancel</button>}
              </dd>
            </>
          )}
        </dl>
        {err && <div className="perr" role="alert">{err}</div>}
        {notice && (
          <div className="fbar" role="status">
            <span className="msg ok">{notice.text}</span>
            {notice.reload && <button type="button" className="btn sm" onClick={() => window.location.reload()}>Reload</button>}
          </div>
        )}
        {confirmRemove && (
          <div className="confirm" role="alertdialog" aria-labelledby="access-confirm-t">
            <p id="access-confirm-t">Remove the access password? Anyone on the LAN will be able to open the app.</p>
            <div className="cbtns">
              <button type="button" className="btn sm" autoFocus onClick={() => setConfirmRemove(false)}>Cancel</button>
              <button type="button" className="btn sm dangerfill" disabled={busy} onClick={removePassword}>{busy ? "Removing…" : "Remove password"}</button>
            </div>
          </div>
        )}
      </form>
    </div>
  );
}

/**
 * #64p: "· This Mac: Whisper 5 min, text model 5 min" — the default worker's timers. No polling: it reads on mount,
 * again whenever its tab becomes active (a timer changed on Machines & models shows here at once), and when the
 * browser tab comes back visible while this tab is the one open. A hidden tab never reads.
 */
function IdlePointerSummary({ active }: { active: boolean }) {
  const def = useStore((s) => s.workers?.find((x) => x.is_default) ?? null);
  const idle = useWorkerIdle(def?.id, false);
  const { read } = idle;
  const first = useRef(true);
  useEffect(() => {
    // The hook's own mount read covers the first render; later activations re-read.
    if (first.current) {
      first.current = false;
      return;
    }
    if (active) void read();
  }, [active, read]);
  useEffect(() => {
    if (!active) return;
    const onVis = () => {
      if (document.visibilityState !== "hidden") void read();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, [active, read]);
  const line = idle.data ? pointerSummary(idle.data) : "";
  return line ? <span className="sub">· {line}</span> : null;
}

/** `active`: its System tab is the one shown (re-reads the idle pointer on activation). Standalone renders = true. */
export function SettingsCard({ active = true }: { active?: boolean }) {
  const s = useStore((x) => x.settings);
  const [ret, setRet] = useState<Record<RetKey, Draft>>({ audio_retention_days: toDraft(7), transcript_retention_days: toDraft(null), document_retention_days: toDraft(null) });
  const [filler, setFiller] = useState(true);
  const [liveDef, setLiveDef] = useState(false);
  const [liveLat, setLiveLat] = useState<"faster" | "balanced" | "accurate">("balanced");
  // P3.8 · S2 (change 34a): quiet speech boost, saved with the rest of this form.
  const [quietBoost, setQuietBoost] = useState<QuietMode>("auto");
  const [quietDoc, setQuietDoc] = useState(false);
  // P3.8 · S4 (change 36f): "From a link" import — the whole feature switch, saved with this form.
  const [linkImport, setLinkImport] = useState(true);
  const [msg, setMsg] = useState<{ tone: "ok" | "err" | ""; text: string }>({ tone: "", text: "" });
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<{ text: string; patch: Partial<Settings> } | null>(null);
  /** Your changes, measured against the snapshot the form started from (not the live value: see #69a). */
  const patchFrom = (b: Settings | null): Partial<Settings> => {
    const p: Partial<Settings> = {};
    if (!b) return p;
    for (const r of RET_ROWS) {
      const v = fromDraft(ret[r.key]);
      if (v !== (b[r.key] ?? null)) p[r.key] = v;
    }
    if (filler !== (b.filler_filter ?? true)) p.filler_filter = filler;
    if (liveDef !== (b.live_default ?? false)) p.live_default = liveDef;
    if (liveLat !== (b.live_latency ?? "balanced")) p.live_latency = liveLat;
    if (quietBoost !== (b.quiet_boost ?? "auto")) p.quiet_boost = quietBoost;
    if (linkImport !== (b.import_enabled ?? true)) p.import_enabled = linkImport;
    return p;
  };
  // #69a: a clean form takes a change made elsewhere silently; a dirty one keeps your draft and says what moved.
  const rd = useRemoteDraft(s, (b) => Object.keys(patchFrom(b)).length > 0, { fields: SET_FIELDS, edited: (b: Settings) => Object.keys(patchFrom(b)) });
  const base = rd.base;
  /** S7: our own Save's answer becomes the base without refilling the form (text typed during the save stays). */
  const adopting = useRef(false);
  // Fills the form from the base (it used to follow every settings answer, which wiped a draft).
  useEffect(() => {
    if (!base) return;
    if (adopting.current) {
      adopting.current = false;
      return;
    }
    setRet({
      audio_retention_days: toDraft(base.audio_retention_days),
      transcript_retention_days: toDraft(base.transcript_retention_days ?? null),
      document_retention_days: toDraft(base.document_retention_days ?? null),
    });
    setFiller(base.filler_filter ?? true);
    setLiveDef(base.live_default ?? false);
    setLiveLat(base.live_latency ?? "balanced");
    setQuietBoost(base.quiet_boost ?? "auto");
    setLinkImport(base.import_enabled ?? true);
  }, [base]);
  const anyBad = RET_ROWS.some((r) => badDays(ret[r.key]));
  const qnums = quietNumbers(s);
  // The hint names the caps the backend enforces (change 36f); the defaults are the approved 3 h / 1 GB.
  const linkHours = hoursLabel(s?.import_max_minutes ?? 180);
  const linkSize = sizeLabel(s?.import_max_mb ?? 1024);

  // Save sends only the fields you changed: a setting changed elsewhere that you didn't touch survives it.
  const patch = patchFrom(base);
  const dirty = Object.keys(patch).length > 0;
  const reload = () => {
    rd.reload();
    setConfirm(null);
    setMsg({ tone: "ok", text: RELOADED_TEXT });
  };
  const elsewhere = (k: keyof typeof SET_FIELDS) => (rd.overlapKeys.includes(k) ? <ElsewhereChip value={settingValueText(k, rd.theirs(k))} /> : null);
  const clearMsg = () => setMsg({ tone: "", text: "" });

  async function commit(p: Partial<Settings>) {
    setBusy(true);
    try {
      const saved = await api.saveSettings(p);
      setSettings(saved);
      adopting.current = true;
      rd.adopt(saved);
      setMsg({ tone: "ok", text: "Saved" });
      setConfirm(null);
    } catch (err) {
      setMsg({ tone: "err", text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(false);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!s || anyBad || !dirty) return;
    clearMsg();
    const shrinking = RET_ROWS.some((r) => r.key in patch && lowers((base ?? s)[r.key] ?? null, patch[r.key] ?? null));
    if (shrinking) {
      setBusy(true);
      try {
        const { would_delete: w } = await api.dryRunSettings(patch);
        if (w.audio + w.transcripts + w.documents > 0) {
          setConfirm({ text: `This will delete ${deletionSummary(w)} now. Files in ~/Downloads/whisper-asr are never touched.`, patch });
          return;
        }
      } catch (err) {
        setMsg({ tone: "err", text: `Couldn't check what would be deleted: ${err instanceof Error ? err.message : String(err)}` });
        return;
      } finally {
        setBusy(false);
      }
    }
    commit(patch);
  }

  const setRow = (k: RetKey, d: Partial<Draft>) => {
    setRet((x) => ({ ...x, [k]: { ...x[k], ...d } }));
    clearMsg();
    setConfirm(null);
  };

  return (
    <section className="card" aria-labelledby="h-set">
      <form onSubmit={save} noValidate>
        <div className="ch">
          <h2 id="h-set">Settings</h2>
          <span className="end">
            {msg.text && <span className={`smsg ${msg.tone}`} role={msg.tone === "err" ? "alert" : "status"}>{msg.text}</span>}
            <SaveButton type="submit" dirty={!!s && dirty} busy={busy} invalid={anyBad || !!confirm} />
          </span>
        </div>
        <ChangedElsewhere show={!!s && rd.changed.length > 0} changed={rd.changed} overlap={rd.overlap} onReload={reload} what="settings" />
        {!s ? (
          <div className="hint" aria-busy="true">Loading settings…</div>
        ) : (
          <>
            <div className="subh kvh">Retention</div>
            <dl className="kv">
              {RET_ROWS.map((r) => {
                const d = ret[r.key];
                const id = `set-${r.key}`;
                return (
                  <Fragment key={r.key}>
                    <dt><label htmlFor={id}>{r.label}</label></dt>
                    <dd>
                      <input id={id} className="setin" type="number" inputMode="numeric" min={0} step={1} value={d.never ? "" : d.days} placeholder={d.never ? "—" : ""} disabled={d.never}
                        aria-invalid={badDays(d)} aria-describedby={`${id}-h`} onChange={(e) => setRow(r.key, { days: e.target.value })} />
                      <span>days</span>
                      <label className="chk">
                        <input type="checkbox" checked={d.never} onChange={(e) => setRow(r.key, { never: e.target.checked, days: e.target.checked ? d.days : d.days || (r.key === "audio_retention_days" ? "7" : "30") })} />
                        Never
                      </label>
                      {elsewhere(r.key) ?? (r.note && <span id={`${id}-h`} className="sub">({r.note})</span>)}
                    </dd>
                  </Fragment>
                );
              })}
              {/* MI · #64p: the global idle row is now a pointer to the per-worker setting. */}
              <dt>Unload when idle</dt>
              <dd>
                <span className="iptr">Set per model on each worker</span>
                <a className="link" href="#/system?tab=workers">Open Machines &amp; models</a>
                <IdlePointerSummary active={active} />
              </dd>
              <dt><label htmlFor="set-filler">Filter Whisper filler lines</label></dt>
              <dd>
                <span className="chk">
                  <input id="set-filler" type="checkbox" checked={filler} aria-describedby="set-filler-h" onChange={(e) => { setFiller(e.target.checked); clearMsg(); }} />
                  <span aria-hidden="true">{filler ? "On" : "Off"}</span>
                </span>
                {elsewhere("filler_filter")}
                <span id="set-filler-h" className="sub">drops the made-up lines Whisper adds on silence (“Thanks for watching”, “اشتركوا في القناة”…)</span>
              </dd>
              {/* P3.8 · S2 (change 34a): quiet speech boost — Auto / Off / Always, with the numbers behind it */}
              <dt id="set-quiet-l">Quiet speech</dt>
              <dd>
                <div className="seg sm" role="group" aria-labelledby="set-quiet-l">
                  {(["auto", "off", "always"] as const).map((m) => (
                    <button key={m} type="button" aria-pressed={quietBoost === m} onClick={() => { setQuietBoost(m); clearMsg(); }}>
                      {{ auto: "Auto", off: "Off", always: "Always" }[m]}
                    </button>
                  ))}
                </div>
                {elsewhere("quiet_boost")}
                <span className="sub">{QUIET_HINT[quietBoost]}</span>
                <button
                  type="button"
                  className="qwhy"
                  aria-expanded={quietDoc}
                  aria-controls="set-quiet-doc"
                  onClick={() => setQuietDoc((o) => !o)}
                >
                  How this works
                  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
                </button>
              </dd>
              {quietDoc && (
                <div className="qdoc" id="set-quiet-doc">
                  <div className="qnums">
                    <div className="qnum"><div className="micro">Boost up to</div><b>+{qnums.maxGain} dB</b></div>
                    <div className="qnum"><div className="micro">Target level</div><b>{fmtDb(qnums.target)} dBFS</b></div>
                    <div className="qnum"><div className="micro">Quiet below</div><b>{fmtDb(qnums.below)} dBFS</b></div>
                    <div className="qnum"><div className="micro">Background</div><b>{qnums.snr} dB quieter</b></div>
                  </div>
                  <p>One gain for the whole recording, never per word. The loudest peak is kept under −1 dBFS, so nothing clips. Noisy recordings are left alone — boosting the hiss would make the transcript worse. Live measures once, after 5 s, and keeps that gain for the session.</p>
                </div>
              )}
              {/* P3.8 · S4 (change 36f): Link import — the whole feature switch; Off hides "From a link" */}
              <dt><label htmlFor="set-link">Link import</label></dt>
              <dd>
                <span className="chk">
                  <input id="set-link" type="checkbox" checked={linkImport} aria-describedby="set-link-h" onChange={(e) => { setLinkImport(e.target.checked); clearMsg(); }} />
                  <span aria-hidden="true">{linkImport ? "On" : "Off"}</span>
                </span>
                {elsewhere("import_enabled")}
                <span id="set-link-h" className="sub">Fetch the audio from a link on this machine with yt-dlp · up to {linkHours} / {linkSize}. Off hides “From a link”.</span>
              </dd>
              {/* P3.5 Live transcription defaults (the recorder remembers per-browser overrides) */}
              <dt id="set-live-l">Live transcript by default</dt>
              <dd>
                <div className="seg sm" role="group" aria-labelledby="set-live-l">
                  <button type="button" aria-pressed={liveDef} onClick={() => { setLiveDef(true); clearMsg(); }}>On</button>
                  <button type="button" aria-pressed={!liveDef} onClick={() => { setLiveDef(false); clearMsg(); }}>Off</button>
                </div>
                {elsewhere("live_default")}
              </dd>
              <dt id="set-lat-l">Live latency</dt>
              <dd>
                <div className="seg sm" role="group" aria-labelledby="set-lat-l">
                  {(["faster", "balanced", "accurate"] as const).map((l) => (
                    <button key={l} type="button" aria-pressed={liveLat === l} onClick={() => { setLiveLat(l); clearMsg(); }}>
                      {{ faster: "Faster (~3 s)", balanced: "Balanced (~5 s)", accurate: "Accurate (~8 s)" }[l]}
                    </button>
                  ))}
                </div>
                {elsewhere("live_latency")}
                <span className="sub">the model stays loaded while recording</span>
              </dd>
            </dl>
            {confirm && (
              <div className="confirm" role="alertdialog" aria-labelledby="ret-confirm-t">
                <p id="ret-confirm-t">{confirm.text}</p>
                <div className="cbtns">
                  <button type="button" className="btn sm" onClick={() => setConfirm(null)} autoFocus>Cancel</button>
                  <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => commit(confirm.patch)}>{busy ? "Deleting…" : "Delete & save"}</button>
                </div>
              </div>
            )}
          </>
        )}
      </form>
      <AccessBlock />
      {/* P8 · S1 (change 43, approved): "Clear all history" at the end of Settings, under Access */}
      <HistoryBlock />
    </section>
  );
}

/**
 * Where the page opens: explicit `?tab=` → legacy `?providers` (= Documents) → Machines & models.
 * Owner request (29 Oct 2026) overrides change 32a's "last tab remembered": a plain `#/system` — the sidebar and
 * phone nav link — always opens the first tab. The old `localStorage["system.tab"]` value is no longer read or
 * written; a stale one left in a browser is ignored. An explicit but unknown `?tab=` falls back to the first tab
 * (the URL is normalised on mount). #56m: the retired `workers` / `docs` ids open their merged tab.
 */
export function resolveSystemTab(tab?: SystemTab, hash = window.location.hash): SystemTab {
  const params = new URLSearchParams(hash.split("?")[1] ?? "");
  const raw = params.get("tab");
  if (raw != null) return isSystemTab(raw) ? raw : isSystemSection(raw) ? SYSTEM_SECTIONS[raw] : "machine";
  if (isSystemTab(tab)) return tab;
  if (params.has("providers")) return "text";
  return "machine";
}

/** #56m: the section heading a deep link lands on (`?tab=workers`, `?tab=docs`, the legacy `?providers`). */
export function systemSectionOf(hash = window.location.hash): SystemSection | null {
  const params = new URLSearchParams(hash.split("?")[1] ?? "");
  const raw = params.get("tab");
  if (isSystemSection(raw)) return raw;
  if (raw == null && params.has("providers")) return "docs";
  return null;
}

/**
 * Land on a section heading after the panel is shown (the heading has `scroll-margin-top` for the sticky bar).
 * QA-2: on a large screen the This machine cards above Workers & models are still loading when the page opens, so
 * the heading moves down after the first jump. The jump is repeated whenever the panel changes size, for at most
 * ~2 s, and stops at once when the owner scrolls or types themselves.
 */
function scrollToSection(sec: SystemSection) {
  const go = () => document.getElementById(`sec-${sec}`)?.scrollIntoView?.({ block: "start" });
  setTimeout(() => {
    go();
    const panel = document.getElementById(`sec-${sec}`)?.closest(".stpanel");
    if (!panel || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => go());
    const stop = () => {
      ro.disconnect();
      clearTimeout(t);
      for (const ev of ["wheel", "touchstart", "keydown", "mousedown"]) window.removeEventListener(ev, stop, true);
    };
    const t = setTimeout(stop, 2000);
    for (const ev of ["wheel", "touchstart", "keydown", "mousedown"]) window.addEventListener(ev, stop, { capture: true, passive: true });
    ro.observe(panel);
  }, 0);
}

/** `#/system` is the canonical URL for the first tab; the other sections carry `?tab=<id>`. */
const urlForTab = (id: SystemTab) => (id === "machine" ? "#/system" : `#/system?tab=${id}`);

/** Rewrite the hash through the History API so the router (and the page) is not re-rendered. */
function writeSystemUrl(id: SystemTab) {
  const href = urlForTab(id);
  if (window.location.hash === href) return;
  try {
    history.replaceState(history.state, "", href);
  } catch {
    /* file:// */
  }
}

export function SystemPage({ tab }: { tab?: SystemTab }) {
  // Change 27a: with the host helper online, the This machine card offers setup itself (no terminal banner).
  const helperOnline = useStore((s) => !!s.host?.helper.online);
  // Count chip: the worker rows the Workers card actually lists. `shownWorkers` is that card's own filter,
  // and the number selector keeps the page still when host/worker refreshes arrive. #56m: it moved with the
  // Workers & models section to Machines & models.
  const workerCount = useStore((s) => shownWorkers(s.workers, s.host?.platform === "linux").length);
  // Change 33: the Dictionary tab's chip counts every saved vocabulary term (the card reports its own list).
  const [vocabCount, setVocabCount] = useState(0);
  const [active, setActive] = useState<SystemTab>(() => resolveSystemTab(tab));
  // #56m: read before the URL is made canonical (the effect below rewrites `?tab=workers` to `#/system`).
  const [landing] = useState(() => systemSectionOf());

  // replaceState (not location.hash) keeps the router asleep: the page is not re-rendered on a tab change.
  useEffect(() => {
    writeSystemUrl(active);
  }, [active]);

  // #56m: a `?tab=workers` / `?tab=docs` deep link lands on its section heading.
  useEffect(() => {
    if (landing) scrollToSection(landing);
  }, [landing]);

  // A System link followed while the page is already open (a legacy `?providers` bookmark, a pasted `?tab=`
  // URL, or the sidebar's bare `#/system`) changes only the hash, so the page never re-mounts. Our own tab
  // clicks use replaceState and fire no event, so this never fights them.
  useEffect(() => {
    const onHash = () => {
      const hash = window.location.hash;
      if (!hash.startsWith("#/system")) return;
      const wanted = resolveSystemTab(undefined, hash);
      const sec = systemSectionOf(hash);
      if (wanted !== active) setActive(wanted);
      if (sec) scrollToSection(sec);
      // Always leave a canonical URL — even when the panel already matches (a bare `#/system` is the first tab).
      writeSystemUrl(wanted);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [active]);

  // Owner request (29 Oct 2026): every tab click lands at the top of the page, the open tab included.
  const select = (id: SystemTab) => {
    scrollPageTop();
    setActive(id);
  };

  // #56m option A (approved 2026-10-29): five tabs. A merged tab shows its sections one after another, each
  // under a small heading; group ids reuse the first member's id (`machine`, `text`).
  const tabs: SectionTab<SystemTab>[] = [
    { id: "machine", label: "Machines & models", count: workerCount },
    { id: "dictionary", label: "Dictionary", count: vocabCount },
    { id: "text", label: "Text & documents" },
    { id: "storage", label: "Storage & access" },
    { id: "connections", label: "Connections" },
  ];

  return (
    <main className="page" id="p-system">
      {!helperOnline && <SetupBanner />}
      <SectionTabs tabs={tabs} value={active} onChange={select} label="System sections" />
      <div className="stpanel" role="tabpanel" id="stpanel-machine" aria-labelledby="sttab-machine" tabIndex={0} hidden={active !== "machine"}>
        <PanelActive.Provider value={active === "machine"}>
        <h2 className="syssec" id="sec-machine">This machine</h2>
        <div className="stsec sysgrid">
          {/* Design change 27a (approved): detect / set up / start this machine's worker via the host helper */}
          <ThisMachineCard />
          {/* P8 · S4 (change 42i) + G2-S2 (#55e): one-click dictation setup on Linux and macOS (nothing elsewhere) */}
          <DictationCard />
          <ContainersCard />
        </div>
        <h2 className="syssec" id="sec-workers">Workers &amp; models</h2>
        <div className="stsec sysgrid" id="stsec-workers">
          {/* Design change 11 (approved): which machine transcribes */}
          <WorkersCard />
          <WorkerCard />
        </div>
        </PanelActive.Provider>
      </div>
      <div className="stpanel sysgrid" role="tabpanel" id="stpanel-dictionary" aria-labelledby="sttab-dictionary" tabIndex={0} hidden={active !== "dictionary"}>
        <PanelActive.Provider value={active === "dictionary"}>
        {/* Design change 33 (approved): the owner's Dictionary card, incl. change 40's suggestions from their edits */}
        <VocabularyCard onCount={setVocabCount} />
        </PanelActive.Provider>
      </div>
      <div className="stpanel" role="tabpanel" id="stpanel-text" aria-labelledby="sttab-text" tabIndex={0} hidden={active !== "text"}>
        <PanelActive.Provider value={active === "text"}>
        <h2 className="syssec" id="sec-text">Wording</h2>
        <div className="stsec sysgrid">
          {/* Design change 37 (approved): the Text model card; change 51: it shares the Wording section with Clean up,
              side by side on desktop and stacked below 1181 px (no wrapper: both are direct grid children). */}
          <TextModelCard />
          <CleanUpCard />
        </div>
        <h2 className="syssec" id="sec-docs">Documents</h2>
        <div className="stsec sysgrid" id="stsec-docs">
          {/* Design change 10 (approved): Document generation providers */}
          <ProvidersCard />
          {/* Design change 10b (approved): editable document prompts */}
          <PromptsCard />
        </div>
        </PanelActive.Provider>
      </div>
      <div className="stpanel sysgrid" role="tabpanel" id="stpanel-storage" aria-labelledby="sttab-storage" tabIndex={0} hidden={active !== "storage"}>
        <PanelActive.Provider value={active === "storage"}>
        <SettingsCard active={active === "storage"} />
        {/* API keys per client (owner, 8 Nov; mockup waived): under the access password */}
        <ApiKeysCard />
        </PanelActive.Provider>
      </div>
      <div className="stpanel sysgrid" role="tabpanel" id="stpanel-connections" aria-labelledby="sttab-connections" tabIndex={0} hidden={active !== "connections"}>
        <PanelActive.Provider value={active === "connections"}>
        {/* #56 + #60 (MU56): Home Assistant (Wyoming) listeners + network access; #56n/#64 the LM Studio conversation proxy (LmProxyCard, rendered by HomeAssistantCard) */}
        <HomeAssistantCard active={active === "connections"} />
        </PanelActive.Provider>
      </div>
    </main>
  );
}
