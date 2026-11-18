/**
 * #71-8 (approved 9 Nov): Storage & access as four tiles, one job and one button each. This file holds three of
 * them — Retention, Transcription defaults and Access password (API keys is ApiKeys.tsx). Each card has its own
 * Save, its own #69a "Changed elsewhere" (naming only its own fields) and sends only the fields it edits.
 */
import { Fragment, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { loadSettings, setAuthRequired, setSettings, useStore } from "../api/store";
import { SaveButton } from "./Buttons";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";
import { spellFingerprint } from "../lib/remoteServer";
import { ChangedElsewhere, ElsewhereChip } from "./ChangedElsewhere";
import { RELOADED_TEXT, useRemoteDraft } from "../lib/remoteDraft";
import { HistoryBlock } from "./HistoryBlock";
import { NetworkBanner } from "./NetworkOpen";
import { StatusChip } from "./StatusChip";
import { SkeletonRows, SysError } from "./SysStates";
import { Switch } from "./Switch";
import { useTileReport, type TileSummary } from "./SystemLayout";
import { deletionSummary, plural } from "../lib/format";
import { hrefFor } from "../lib/router";
import { fmtDb, QUIET_HINT, quietNumbers } from "../lib/quiet";
import { hoursLabel, sizeLabel } from "../lib/link";
import { useChange } from "../api/changes";
import type { Consent, DraftPast, NoteTemplate, QuietMode, Settings, TlsInfo } from "../api/types";
import { builtinOf } from "../lib/noteTemplates";

type RetKey = "audio_retention_days" | "transcript_retention_days" | "document_retention_days";
const RET_ROWS: { key: RetKey; label: string; note?: string }[] = [
  { key: "audio_retention_days", label: "Audio", note: "0 = delete right after transcription" },
  { key: "transcript_retention_days", label: "Transcripts", note: "deletes the whole job" },
  { key: "document_retention_days", label: "Documents", note: "app copies only" },
];
/**
 * #71-11: before the settings arrive each Storage card shows fixed-height skeleton rows; a failed read is the one
 * error strip, and Try again reads the settings again. Its tile says the same ("Couldn't load").
 */
function SettingsPending({ rows }: { rows: number }) {
  const err = useStore((x) => x.settingsError);
  return err ? <SysError onRetry={() => void loadSettings()}>Couldn&apos;t load the settings: {err}</SysError> : <SkeletonRows rows={rows} label="Loading settings…" />;
}
/** The tile of a Storage card while its settings are not there yet. */
const pendingTile = (err: string | null): TileSummary => (err ? { tone: "bad", word: "Couldn't load" } : { loading: true });

interface Draft { days: string; never: boolean }
const toDraft = (v: number | null): Draft => ({ days: v == null ? "" : String(v), never: v == null });
const fromDraft = (d: Draft): number | null => (d.never ? null : Number(d.days));
const badDays = (d: Draft) => !d.never && (d.days === "" || !Number.isInteger(Number(d.days)) || Number(d.days) < 0 || Number(d.days) > 36500);
/** A window shrinks when Never becomes a number, or the number goes down. */
export const lowers = (oldV: number | null, newV: number | null) => newV != null && (oldV == null || newV < oldV);

/** #69a: each card's own fields, named in its "Changed elsewhere" note. */
const RETENTION_FIELDS = {
  audio_retention_days: "Audio",
  transcript_retention_days: "Transcripts",
  document_retention_days: "Documents",
} as const;
const TRANSCRIPTION_FIELDS = {
  filler_filter: "Filler filter",
  quiet_boost: "Quiet speech",
  import_enabled: "Link import",
  speakers_auto: "Find speakers",
  echo_filter: "Hide call echo",
  live_default: "Live transcript",
  live_latency: "Live latency",
} as const;
type SetKey = keyof typeof RETENTION_FIELDS | keyof typeof TRANSCRIPTION_FIELDS;

const QUIET_WORD: Record<string, string> = { auto: "Auto", off: "Off", always: "Always" };
const LATENCY_WORD: Record<string, string> = { faster: "Faster", balanced: "Balanced", accurate: "Accurate" };

/** The other value, as the row would show it (`Elsewhere: 30 days`). */
function settingValueText(k: SetKey, v: unknown): string {
  switch (k) {
    case "audio_retention_days":
    case "transcript_retention_days":
    case "document_retention_days":
      return v == null ? "Never" : `${v} days`;
    case "quiet_boost":
      return QUIET_WORD[String(v ?? "auto")] ?? String(v);
    case "live_latency":
      return LATENCY_WORD[String(v ?? "balanced")] ?? String(v);
    case "filler_filter":
    case "import_enabled":
    case "speakers_auto":
    case "echo_filter":
      return v === false ? "Off" : "On";
    case "live_default":
      return v === true ? "On" : "Off";
  }
}

const days = (v: number | null | undefined) => (v == null ? "never" : `${v} d`);
/** Retention tile: "audio 7 d · transcripts never". */
const retentionSummary = (s: Settings) => `audio ${days(s.audio_retention_days)} · transcripts ${days(s.transcript_retention_days)}`;
/** Transcription defaults tile: "quiet auto · live balanced · speakers on". */
const transcriptionSummary = (s: Settings) =>
  `quiet ${s.quiet_boost ?? "auto"} · live ${s.live_latency ?? "balanced"} · speakers ${s.speakers_auto === false ? "off" : "on"}`;
/** "1 minute", "2 minutes", "90 s". */
const minLabel = (sec: number) => (sec % 60 ? `${sec} s` : `${sec / 60} minute${sec === 60 ? "" : "s"}`);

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

type Msg = { tone: "ok" | "err" | ""; text: string };

/**
 * The part both settings forms share: a draft measured against the snapshot it started from (#69a), a Save that
 * sends only the changed keys, and the message beside the button. `patchFrom` lists only the card's own keys.
 */
function useSettingsForm(fields: Record<string, string>, patchFrom: (b: Settings | null) => Partial<Settings>) {
  const s = useStore((x) => x.settings);
  const rd = useRemoteDraft(s, (b) => Object.keys(patchFrom(b)).length > 0, { fields, edited: (b: Settings) => Object.keys(patchFrom(b)) });
  const [msg, setMsg] = useState<Msg>({ tone: "", text: "" });
  const [busy, setBusy] = useState(false);
  /** S7: our own Save's answer becomes the base without refilling the form (text typed during the save stays). */
  const adopting = useRef(false);
  const clearMsg = () => setMsg({ tone: "", text: "" });
  async function commit(p: Partial<Settings>, after?: () => void) {
    setBusy(true);
    try {
      const saved = await api.saveSettings(p);
      setSettings(saved);
      adopting.current = true;
      rd.adopt(saved);
      setMsg({ tone: "ok", text: "Saved" });
      after?.();
    } catch (err) {
      setMsg({ tone: "err", text: errText(err) });
    } finally {
      setBusy(false);
    }
  }
  const elsewhere = (k: SetKey) => (rd.overlapKeys.includes(k) ? <ElsewhereChip value={settingValueText(k, rd.theirs(k))} /> : null);
  return { s, rd, msg, setMsg, busy, setBusy, adopting, clearMsg, commit, elsewhere };
}

/** Fills a form from the base, except right after our own Save (the answer is adopted without a refill). */
function useFillFrom(base: Settings | null, adopting: React.MutableRefObject<boolean>, fill: (b: Settings) => void) {
  useEffect(() => {
    if (!base) return;
    if (adopting.current) {
      adopting.current = false;
      return;
    }
    fill(base);
  }, [base]); // eslint-disable-line react-hooks/exhaustive-deps
}

function SaveMsg({ msg }: { msg: Msg }) {
  return msg.text ? <span className={`smsg ${msg.tone}`} role={msg.tone === "err" ? "alert" : "status"}>{msg.text}</span> : null;
}

// ------------------------------------------------------------------------------------------------ Retention

/** Retention: Audio / Transcripts / Documents, its own Save (dry run before a shrink), Clear all history below. */
export function RetentionCard() {
  const [ret, setRet] = useState<Record<RetKey, Draft>>({ audio_retention_days: toDraft(7), transcript_retention_days: toDraft(null), document_retention_days: toDraft(null) });
  const [confirm, setConfirm] = useState<{ text: string; patch: Partial<Settings> } | null>(null);
  const patchFrom = (b: Settings | null): Partial<Settings> => {
    const p: Partial<Settings> = {};
    if (!b) return p;
    for (const r of RET_ROWS) {
      const v = fromDraft(ret[r.key]);
      if (v !== (b[r.key] ?? null)) p[r.key] = v;
    }
    return p;
  };
  const f = useSettingsForm(RETENTION_FIELDS, patchFrom);
  const { s, rd, busy } = f;
  const base = rd.base;
  useFillFrom(base, f.adopting, (b) =>
    setRet({
      audio_retention_days: toDraft(b.audio_retention_days),
      transcript_retention_days: toDraft(b.transcript_retention_days ?? null),
      document_retention_days: toDraft(b.document_retention_days ?? null),
    }),
  );
  const settingsErr = useStore((x) => x.settingsError);
  useTileReport("retention", s ? { value: retentionSummary(s) } : pendingTile(settingsErr));

  const anyBad = RET_ROWS.some((r) => badDays(ret[r.key]));
  const patch = patchFrom(base);
  const dirty = Object.keys(patch).length > 0;
  const reload = () => {
    rd.reload();
    setConfirm(null);
    f.setMsg({ tone: "ok", text: RELOADED_TEXT });
  };

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!s || anyBad || !dirty) return;
    f.clearMsg();
    const shrinking = RET_ROWS.some((r) => r.key in patch && lowers((base ?? s)[r.key] ?? null, patch[r.key] ?? null));
    if (shrinking) {
      f.setBusy(true);
      try {
        const { would_delete: w } = await api.dryRunSettings(patch);
        if (w.audio + w.transcripts + w.documents > 0) {
          setConfirm({ text: `This will delete ${deletionSummary(w)} now. Files in ~/Downloads/whisper-asr are never touched.`, patch });
          return;
        }
      } catch (err) {
        f.setMsg({ tone: "err", text: `Couldn't check what would be deleted: ${errText(err)}` });
        return;
      } finally {
        f.setBusy(false);
      }
    }
    void f.commit(patch, () => setConfirm(null));
  }

  const setRow = (k: RetKey, d: Partial<Draft>) => {
    setRet((x) => ({ ...x, [k]: { ...x[k], ...d } }));
    f.clearMsg();
    setConfirm(null);
  };

  return (
    <section className="card sysret" aria-labelledby="h-set">
      <form onSubmit={save} noValidate>
        <div className="ch">
          <h2 id="h-set">Retention</h2>
          <span className="end">
            <SaveMsg msg={f.msg} />
            <SaveButton type="submit" dirty={!!s && dirty} busy={busy} invalid={anyBad || !!confirm} />
          </span>
        </div>
        <ChangedElsewhere show={!!s && rd.changed.length > 0} changed={rd.changed} overlap={rd.overlap} onReload={reload} what="retention" />
        {!s ? (
          <SettingsPending rows={3} />
        ) : (
          <>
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
                      {/* #71-7: the one on/off control; same draft (and so the same PUT) as the old checkbox. */}
                      <Switch className="ret-never" checked={d.never} stateWord={false} onChange={(never) => setRow(r.key, { never, days: never ? d.days : d.days || (r.key === "audio_retention_days" ? "7" : "30") })}>
                        <span className="lstate solo">Never</span>
                      </Switch>
                      {f.elsewhere(r.key) ?? (r.note && <span id={`${id}-h`} className="sub">({r.note})</span>)}
                    </dd>
                  </Fragment>
                );
              })}
            </dl>
            {confirm && (
              <div className="confirm" role="alertdialog" aria-labelledby="ret-confirm-t">
                <p id="ret-confirm-t">{confirm.text}</p>
                <div className="cbtns">
                  <button type="button" className="btn sm" onClick={() => setConfirm(null)} autoFocus>Cancel</button>
                  <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void f.commit(confirm.patch, () => setConfirm(null))}>{busy ? "Deleting…" : "Delete & save"}</button>
                </div>
              </div>
            )}
          </>
        )}
      </form>
      {/* P8 · S1 (change 43) unchanged inside; #71-8 draws it as the red danger row at the bottom of Retention. */}
      <div className="sysdanger">
        <HistoryBlock />
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------ Transcription defaults

type Latency = "faster" | "balanced" | "accurate";

/** How every new recording is handled: Live by default, Live latency, Quiet speech, Filter filler lines, Link import, Find speakers, Hide call echo. */
export function TranscriptionDefaultsCard() {
  const [filler, setFiller] = useState(true);
  const [liveDef, setLiveDef] = useState(false);
  const [liveLat, setLiveLat] = useState<Latency>("balanced");
  // P3.8 · S2 (change 34a): quiet speech boost.
  const [quietBoost, setQuietBoost] = useState<QuietMode>("auto");
  const [quietDoc, setQuietDoc] = useState(false);
  // P3.8 · S4 (change 36f): "From a link" import — the whole feature switch.
  const [linkImport, setLinkImport] = useState(true);
  // P4 S5 (78-10): hide call echo.
  const [echo, setEcho] = useState(true);
  // P4 (78-10): find speakers by itself.
  const [speakers, setSpeakers] = useState(true);
  const patchFrom = (b: Settings | null): Partial<Settings> => {
    const p: Partial<Settings> = {};
    if (!b) return p;
    if (liveDef !== (b.live_default ?? false)) p.live_default = liveDef;
    if (liveLat !== (b.live_latency ?? "balanced")) p.live_latency = liveLat;
    if (quietBoost !== (b.quiet_boost ?? "auto")) p.quiet_boost = quietBoost;
    if (filler !== (b.filler_filter ?? true)) p.filler_filter = filler;
    if (linkImport !== (b.import_enabled ?? true)) p.import_enabled = linkImport;
    if (speakers !== (b.speakers_auto ?? true)) p.speakers_auto = speakers;
    if (echo !== (b.echo_filter ?? true)) p.echo_filter = echo;
    return p;
  };
  const f = useSettingsForm(TRANSCRIPTION_FIELDS, patchFrom);
  const { s, rd, busy } = f;
  useFillFrom(rd.base, f.adopting, (b) => {
    setFiller(b.filler_filter ?? true);
    setLiveDef(b.live_default ?? false);
    setLiveLat(b.live_latency ?? "balanced");
    setQuietBoost(b.quiet_boost ?? "auto");
    setLinkImport(b.import_enabled ?? true);
    setSpeakers(b.speakers_auto ?? true);
    setEcho(b.echo_filter ?? true);
  });
  const settingsErr = useStore((x) => x.settingsError);
  // #79-8: the one-time recording notice; undefined = reading or an older server (no row).
  const [consent, setConsent] = useState<Consent>();
  useEffect(() => {
    let live = true;
    api.consent().then((c) => live && setConsent(c), () => {});
    return () => {
      live = false;
    };
  }, []);
  useTileReport("transcription", s ? { value: transcriptionSummary(s) } : pendingTile(settingsErr));

  const qnums = quietNumbers(s);
  // The hint names the caps the backend enforces (change 36f); the defaults are the approved 3 h / 1 GB.
  const linkHours = hoursLabel(s?.import_max_minutes ?? 180);
  const linkSize = sizeLabel(s?.import_max_mb ?? 1024);
  const patch = patchFrom(rd.base);
  const dirty = Object.keys(patch).length > 0;
  const reload = () => {
    rd.reload();
    f.setMsg({ tone: "ok", text: RELOADED_TEXT });
  };
  const edit = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    f.clearMsg();
  };

  function save(e: React.FormEvent) {
    e.preventDefault();
    if (!s || !dirty) return;
    f.clearMsg();
    void f.commit(patch);
  }

  return (
    <section className="card systrans" aria-labelledby="h-trans">
      <form onSubmit={save} noValidate>
        <div className="ch">
          <h2 id="h-trans">Transcription defaults</h2>
          <span className="note left">how every new recording is handled</span>
          <span className="end">
            <SaveMsg msg={f.msg} />
            <SaveButton type="submit" dirty={!!s && dirty} busy={busy} />
          </span>
        </div>
        <ChangedElsewhere show={!!s && rd.changed.length > 0} changed={rd.changed} overlap={rd.overlap} onReload={reload} what="transcription defaults" />
        {!s ? (
          <SettingsPending rows={5} />
        ) : (
          <dl className="kv">
            {/* P3.5 Live transcription defaults (the recorder remembers per-browser overrides) */}
            <dt id="set-live-l">Live transcript by default</dt>
            <dd className="swrow">
              <Switch id="set-live" checked={liveDef} labelledBy="set-live-l" onChange={edit(setLiveDef)} />
              {f.elsewhere("live_default")}
            </dd>
            <dt id="set-lat-l">Live latency</dt>
            <dd>
              <div className="seg sm" role="group" aria-labelledby="set-lat-l">
                {(["faster", "balanced", "accurate"] as const).map((l) => (
                  <button key={l} type="button" aria-pressed={liveLat === l} onClick={() => edit(setLiveLat)(l)}>
                    {{ faster: "Faster (~3 s)", balanced: "Balanced (~5 s)", accurate: "Accurate (~8 s)" }[l]}
                  </button>
                ))}
              </div>
              {f.elsewhere("live_latency")}
              <span className="sub">the model stays loaded while recording</span>
            </dd>
            {/* P3.8 · S2 (change 34a): quiet speech boost — Auto / Off / Always, with the numbers behind it */}
            <dt id="set-quiet-l">Quiet speech</dt>
            <dd>
              <div className="seg sm" role="group" aria-labelledby="set-quiet-l">
                {(["auto", "off", "always"] as const).map((m) => (
                  <button key={m} type="button" aria-pressed={quietBoost === m} onClick={() => edit(setQuietBoost)(m)}>
                    {QUIET_WORD[m]}
                  </button>
                ))}
              </div>
              {f.elsewhere("quiet_boost")}
              <span className="sub">{QUIET_HINT[quietBoost]}</span>
              <button type="button" className="qwhy" aria-expanded={quietDoc} aria-controls="set-quiet-doc" onClick={() => setQuietDoc((o) => !o)}>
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
            <dt id="set-filler-l">Filter Whisper filler lines</dt>
            <dd className="swrow">
              <Switch id="set-filler" checked={filler} labelledBy="set-filler-l" describedBy="set-filler-h" onChange={edit(setFiller)} />
              {f.elsewhere("filler_filter")}
              <span id="set-filler-h" className="sub">drops the made-up lines Whisper adds on silence (“Thanks for watching”, “اشتركوا في القناة”…)</span>
            </dd>
            {/* P3.8 · S4 (change 36f): Link import — the whole feature switch; Off hides "From a link" */}
            <dt id="set-link-l">Link import</dt>
            <dd className="swrow">
              <Switch id="set-link" checked={linkImport} labelledBy="set-link-l" describedBy="set-link-h" onChange={edit(setLinkImport)} />
              {f.elsewhere("import_enabled")}
              <span id="set-link-h" className="sub">Fetch the audio from a link on this machine with yt-dlp · up to {linkHours} / {linkSize}. Off hides “From a link”.</span>
            </dd>
            {/* P4 (78-10): speakers run by themselves on long uploads/recordings/links (never API, dictation, Home Assistant) */}
            <dt id="set-spk-l">Find speakers</dt>
            <dd className="swrow">
              <Switch id="set-spk" checked={speakers} labelledBy="set-spk-l" describedBy="set-spk-h" onChange={edit(setSpeakers)} />
              {f.elsewhere("speakers_auto")}
              <span id="set-spk-h" className="sub">uploads, recordings and links over {minLabel(s.speakers_min_sec ?? 60)} · not the API, dictation or Home Assistant</span>
            </dd>
            {/* P4 S5 (78-10): call echo — mic lines that repeat the call audio are hidden (reason "echo") */}
            <dt id="set-echo-l">Hide call echo</dt>
            <dd className="swrow">
              <Switch id="set-echo" checked={echo} labelledBy="set-echo-l" describedBy="set-echo-h" onChange={edit(setEcho)} />
              {f.elsewhere("echo_filter")}
              <span id="set-echo-h" className="sub">on calls, hide lines your mic picked up from the speakers · each call can show them again</span>
            </dd>
            {consent && (
              <>
                <dt>Recording notice</dt>
                <dd>
                  {consent.acknowledged_at ? (
                    <StatusChip tone="ok" word={`Acknowledged ${new Date(consent.acknowledged_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`} />
                  ) : (
                    <StatusChip tone="off" word="Not shown yet" />
                  )}
                  <span className="sub">the one-time “Recording other people?” notice</span>
                  {consent.acknowledged_at && (
                    <button type="button" className="btn sm" onClick={() => api.resetConsent().then(setConsent, (e) => f.setMsg({ tone: "err", text: errText(e) }))}>
                      Show it again
                    </button>
                  )}
                </dd>
              </>
            )}
          </dl>
        )}
      </form>
    </section>
  );
}

// ------------------------------------------------------------------------------------------ Access password

/**
 * #77-5 (owner-approved 11 Nov): the HTTPS row — read-only; the fingerprint is the one a paired device compares
 * (`make tls FORCE=1` keeps it, `ROTATE_KEY=1` changes it). Off when `make tls` never ran.
 */
export function HttpsRow({ tls }: { tls: TlsInfo | null }) {
  if (!tls) {
    return (
      <>
        <dt>HTTPS</dt>
        <dd className="https-row">
          <StatusChip tone="off" word="Off" />
          <span className="sub">plain http on the network — run <code>make tls</code> on this machine to add HTTPS for paired devices and phones.</span>
        </dd>
      </>
    );
  }
  const names = Array.isArray(tls.names) && tls.names.length ? `Issued to ${tls.names.join(" · ")}` : "";
  return (
    <>
      <dt>HTTPS</dt>
      <dd className="https-row">
        <StatusChip tone="ok" word="On" />
        <code className="https-url">{tls.url}</code>
        <span className="sub" aria-hidden="true">·</span>
        <span className="https-fp" title={names || undefined}>
          <Icon name="lock" />
          <span role="img" aria-label={`Certificate fingerprint ${spellFingerprint(tls.short)}`}>
            <span aria-hidden="true">{tls.short}</span>
          </span>
        </span>
        <CopyButton text={tls.short} label="Copy fingerprint" icon={false} />
        <span className="sub https-note">
          Paired devices check this fingerprint. <code>make tls FORCE=1</code> keeps it; <code>ROTATE_KEY=1</code> changes it and every paired device must approve it again.
        </span>
      </dd>
    </>
  );
}

/**
 * The optional HTTP Basic password for the whole app. Header: the On/Off chip and one button — Set password /
 * Change password (opens the fields) or Save while they are open. Remove password and Cancel stay in the body.
 * The secret only ever lives in this component's state.
 */
export function AccessPasswordCard() {
  const s = useStore((x) => x.settings);
  const uid = useId();
  const [pw, setPw] = useState("");
  const [repeat, setRepeat] = useState("");
  const [err, setErr] = useState("");
  const [editing, setEditing] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [notice, setNotice] = useState<{ text: string; reload: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const on = s?.access_password_set === true;
  const settingsErr = useStore((x) => x.settingsError);
  // #77-5: this machine's HTTPS certificate (`GET /api/tls`): undefined = reading, null = Off, "na" = an older app.
  const [tls, setTls] = useState<TlsInfo | null | "na" | undefined>(undefined);
  useEffect(() => {
    let live = true;
    api.tls().then(
      (r) => live && setTls(r && typeof r === "object" && "tls" in r ? (r.tls && typeof r.tls.short === "string" ? r.tls : null) : "na"),
      () => live && setTls("na"),
    );
    return () => {
      live = false;
    };
  }, []);
  useTileReport("access", !s ? pendingTile(settingsErr) : on ? { tone: "ok", word: "On", value: "console + API on the network" } : { tone: "off", word: "Off", value: "console + API on the network" });

  const clear = () => {
    setPw("");
    setRepeat("");
  };
  const startEditing = () => {
    setEditing(true);
    setConfirmRemove(false);
    setErr("");
    setNotice(null);
    setTimeout(() => document.getElementById("set-access-pw")?.focus(), 0);
  };
  const cancel = () => {
    setEditing(false);
    clear();
    setErr("");
  };

  async function savePassword(e?: React.FormEvent) {
    e?.preventDefault();
    const bad = passwordError(pw, repeat);
    if (bad) return setErr(bad);
    setBusy(true);
    setErr("");
    try {
      setSettings(await api.saveSettings({ access_password: pw }));
      clear();
      setEditing(false);
      setNotice({ text: "Saved — reload to sign in. Check it from another device to test the network.", reload: true });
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
    <section className="card access sysaccess" aria-labelledby="h-access">
      <div className="ch">
        <h2 id="h-access">Access password</h2>
        <span className="note left">for the console and the API on the network</span>
        {s && (
          <span className="end">
            <StatusChip tone={on ? "ok" : "off"} word={on ? "On" : "Off"} head />
            {editing ? (
              <button type="button" className="btn sm primary" disabled={busy} onClick={() => void savePassword()}>{busy ? "Saving…" : "Save"}</button>
            ) : (
              <button type="button" className="btn sm primary" disabled={busy} onClick={startEditing}>{on ? "Change password" : "Set password"}</button>
            )}
          </span>
        )}
      </div>
      <NetworkBanner onSetPassword={startEditing} hidden={editing} />
      {!s ? (
        <SettingsPending rows={1} />
      ) : (
        <form onSubmit={savePassword} noValidate aria-labelledby="h-access">
          <dl className="kv">
            <dt>Network password</dt>
            <dd>
              {on ? <span className="sub">On — required on the network</span> : <span className="sub">Off — anyone who can reach this app can use it.</span>}
              {on && !editing && (
                <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => { setConfirmRemove(true); setErr(""); setNotice(null); }}>Remove password</button>
              )}
            </dd>
            {tls !== undefined && tls !== "na" && <HttpsRow tls={tls} />}
            {editing && (
              <>
                <dt><label htmlFor="set-access-pw">Password</label></dt>
                <dd>
                  <span className="field">
                    <input id="set-access-pw" type="password" value={pw} autoComplete="new-password" spellCheck={false}
                      aria-invalid={!!err} aria-describedby={`${uid}-hint`}
                      onChange={(e) => { setPw(e.target.value); setErr(""); }} />
                  </span>
                  <span id={`${uid}-hint`} className="sub">Required on the network. Leave unset to keep the app open on the LAN.</span>
                </dd>
                <dt><label htmlFor="set-access-pw2">Repeat password</label></dt>
                <dd>
                  <span className="field">
                    <input id="set-access-pw2" type="password" value={repeat} autoComplete="new-password" spellCheck={false}
                      aria-invalid={!!err} onChange={(e) => { setRepeat(e.target.value); setErr(""); }} />
                  </span>
                  <button type="button" className="btn sm" disabled={busy} onClick={cancel}>Cancel</button>
                </dd>
              </>
            )}
          </dl>
          {/* Enter in a field submits; the visible Save is in the header. */}
          <button type="submit" className="sr" tabIndex={-1} aria-hidden="true" />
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
      )}
      <div className="sysline">This computer (loopback) is always trusted.</div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ Notes

/**
 * #79-12 (approved 11 Nov): the Notes tile. "Note for each recording" (`notes_auto_create`) saves on toggle like
 * Dictation history; Trash is fixed at 30 days; the counts come from the folder list (Trash excluded).
 * #84-3 (approved 16 Nov): "Draft my notes automatically" (`notes_auto_draft`, on by default) saves the same way.
 */
type NotesToggle = { notes_auto_create: boolean } | { notes_auto_draft: boolean };

const PAST_WHY: Record<string, string> = {
  not_matched: "you don't speak in them (no 65 %+ match or This is me)",
  not_diarized: "no speakers found · fix: Re-run ▾ → Find speakers on its page",
  too_little: "too little of your own speech to draft from",
};
/**
 * #92-3 (approved 17 Nov): Templates — the chips on an empty note. Edit inline (name + Markdown), Reset to built-in /
 * Delete, + New template; the whole list is saved with the settings PUT (<= 20, name <= 60, body <= 5 000).
 */
function TemplatesRow({ list }: { list: NoteTemplate[] }) {
  const [ed, setEd] = useState<(NoteTemplate & { at: number }) | null>(null); // at = the index, -1 = new
  const [err, setErr] = useState<{ name?: string; body?: string; save?: string; add?: string }>({});
  const [busy, setBusy] = useState(false);
  const heads = (b: string) => b.split("\n").flatMap((l) => l.match(/^#{1,6}\s+(.+)/)?.[1] ?? []).join(" · ") || b.split("\n")[0];
  // shortcut: two tabs editing templates at once overwrite each other, upgrade to per-template PATCH if that ever matters
  const put = async (next: NoteTemplate[]) => {
    setBusy(true);
    try {
      setSettings(await api.saveSettings({ note_templates: next }));
      setEd(null);
      setErr({});
    } catch (e) {
      setErr({ save: `Couldn't save: ${errText(e)}` });
    }
    setBusy(false);
  };
  const save = () => {
    if (!ed) return;
    const name = ed.name.trim();
    const e = { name: !name || name.length > 60 ? "A name is 1 to 60 characters." : undefined, body: ed.body.length > 5000 ? `Up to 5 000 characters — this one has ${ed.body.length}.` : undefined };
    if (e.name || e.body) return setErr(e);
    const t = { id: ed.id, name, body: ed.body };
    void put(ed.at < 0 ? [...list, t] : list.map((x, i) => (i === ed.at ? t : x)));
  };
  const add = () => (list.length >= 20 ? setErr({ add: "Up to 20 templates — delete one first." }) : (setErr({}), setEd({ id: `t-${Date.now().toString(36)}`, name: "", body: "", at: -1 })));
  const editor = (b: NoteTemplate | undefined) => ed && (
    <li className="editing" key="ed">
      <label className="field narrow"><span className="sr">Template name</span>
        <input dir="auto" value={ed.name} autoFocus aria-invalid={!!err.name || undefined} onChange={(e) => setEd({ ...ed, name: e.target.value })} />
      </label>
      {err.name && <span className="msg bad" role="alert">{err.name}</span>}
      <textarea dir="auto" className="nd-ta" aria-label={`${ed.name || "New"} template (Markdown)`} aria-invalid={!!err.body || undefined} value={ed.body} onChange={(e) => setEd({ ...ed, body: e.target.value })} />
      {err.body && <span className="msg bad" role="alert">{err.body}</span>}
      <span className="nt-sub">Markdown: ## headings, - [ ] to-dos.{b && " Editing a built-in uses your text for Arabic notes too."}</span>
      <div className="row">
        {b ? <button type="button" className="btn sm ghost" disabled={busy} onClick={() => setEd({ ...ed, name: b.name, body: b.body })}>Reset to built-in</button>
          : ed.at >= 0 && <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => void put(list.filter((_, i) => i !== ed.at))}>Delete</button>}
        <span className="sp" />
        <button type="button" className="btn sm" disabled={busy} onClick={() => (setEd(null), setErr({}))}>Cancel</button>
        <button type="button" className="btn sm primary" disabled={busy} onClick={save}>Save</button>
      </div>
      {err.save && <span className="msg bad" role="alert">{err.save}</span>}
    </li>
  );
  return (
    <>
      <dt id="set-tpl-l">Templates</dt>
      <dd>
        <div className="nt-tpl-box">
          {(list.length > 0 || ed) && (
            <ul className="nt-tpl-list" aria-labelledby="set-tpl-l">
              {list.map((t, i) => ed?.at === i ? editor(builtinOf(t.id)) : (
                <li key={t.id}>
                  <b>{t.name}</b>
                  <span className="nt-sub">{heads(t.body)}</span>
                  {builtinOf(t.id) && <span className="nt-chip">Built-in</span>}
                  <button type="button" className="btn sm ghost" aria-label={`Edit ${t.name}`} onClick={() => (setErr({}), setEd({ ...t, at: i }))}>Edit</button>
                </li>
              ))}
              {ed?.at === -1 && editor(undefined)}
            </ul>
          )}
          <button type="button" className="btn sm addbtn" onClick={add}><span aria-hidden="true">+</span>New template</button>
          {err.add && <span className="msg bad" role="alert">{err.add}</span>}
          <span className="sub">Chips on an empty note. Clicking one fills the note once; nothing is added automatically, and a draft from what you said comes first.</span>
        </div>
      </dd>
    </>
  );
}

/**
 * #84-4 (approved 16 Nov): Past recordings — the one-time "Draft notes for past recordings" run and its status. It
 * works while "Draft my notes automatically" is off. Progress comes from `notes` change events (GET again).
 */
function PastRow() {
  const [p, setP] = useState<DraftPast | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () =>
    api.draftPast().then(
      (x) => {
        setP(x);
        setErr(null);
      },
      (e) => setErr(`Couldn't check past recordings: ${errText(e)}`),
    );
  useEffect(() => void load(), []);
  useChange("notes", load);

  async function start() {
    setBusy(true);
    let msg: string | null = null;
    try {
      await api.startDraftPast();
    } catch (e) {
      msg = `Couldn't start: ${errText(e)}`;
    }
    await load(); // a 409 no_text_model / cloud_off comes back as `blocked`
    if (msg) setErr(msg);
    setBusy(false);
  }

  const last = p?.last;
  const skipped = last ? Object.values(last.skipped_by_reason).reduce((a, b) => a + b, 0) : 0;
  const ok = <Icon name="check" size={14} className="ok" />;
  let body: React.ReactNode = null;
  if (!p) body = !err && <span className="sub">Checking…</span>;
  else if (p.running)
    body = (
      <>
        <span className="spin" aria-hidden="true" />
        <b>Drafting {Math.min(p.running.done + 1, p.running.total)} of {p.running.total}…</b>
        <span className="sub">you can leave this page</span>
      </>
    );
  else if (p.blocked)
    body = (
      <>
        <span>{p.blocked === "cloud_off" ? "Your text model is in the cloud and cloud is off." : "No text model set up — drafting needs one."}</span>
        <a href={hrefFor.systemSection("text-model")}>Open Text model</a>
      </>
    );
  else if (p.count > 0)
    body = (
      <>
        <span><b>{p.count}</b> {p.count === 1 ? "recording where you speak has" : "recordings where you speak have"} no draft yet</span>
        <button type="button" className="btn sm" disabled={busy} onClick={() => void start()}>
          <Icon name="spark" />Draft notes for past recordings
        </button>
      </>
    );
  else if (last && last.drafted + skipped > 0)
    body = (
      <>
        {ok}
        <span><b>{last.drafted} drafted</b>{skipped > 0 && ` · ${skipped} skipped`}</span>
        {skipped > 0 && (
          <details>
            <summary>Why {skipped} skipped?</summary>
            <ul>
              {Object.entries(last.skipped_by_reason).filter(([, n]) => n > 0).map(([k, n]) => (
                <li key={k}><b>{n}</b> — {PAST_WHY[k] ?? k.replace(/_/g, " ")}</li>
              ))}
              {last.todos_only > 0 && (
                <li>Also: <b>{last.todos_only}</b> of the {last.drafted} already had your writing → only <b>My to-dos</b> added at the end</li>
              )}
            </ul>
          </details>
        )}
      </>
    );
  else body = <>{ok}<span>All past recordings are drafted</span></>;

  return (
    <>
      <dt id="set-past-l">Past recordings</dt>
      <dd className="past" role="status" aria-labelledby="set-past-l">
        {body}
        {err && <span className="msg bad">{err}</span>}
      </dd>
    </>
  );
}
export function NotesCard() {
  const s = useStore((x) => x.settings);
  const settingsErr = useStore((x) => x.settingsError);
  const [draft, setDraft] = useState<Partial<{ notes_auto_create: boolean; notes_auto_draft: boolean }> | null>(null);
  const [err, setErr] = useState<{ k: string; msg: string } | null>(null);
  const [count, setCount] = useState<{ notes: number; folders: number } | null>(null);
  useEffect(() => {
    let live = true;
    api.noteFolders().then(
      (f) => live && setCount({ notes: f.reduce((n, x) => n + x.count, 0), folders: f.length }),
      () => {
        /* the link still works without the counts */
      },
    );
    return () => {
      live = false;
    };
  }, []);
  const on = draft?.notes_auto_create ?? s?.notes_auto_create !== false;
  const drafting = draft?.notes_auto_draft ?? s?.notes_auto_draft !== false;
  const drafts = `drafts ${drafting ? "on" : "off"}`;
  useTileReport("notes", !s ? pendingTile(settingsErr) : on ? { tone: "ok", word: "On", value: `a note per recording · ${drafts} · Trash 30 d` } : { tone: "off", word: "Off", value: `no automatic notes · ${drafts} · Trash 30 d` });

  async function toggle(next: NotesToggle) {
    setDraft(next);
    setErr(null);
    try {
      setSettings(await api.saveSettings(next));
    } catch (e) {
      setErr({ k: Object.keys(next)[0], msg: `Couldn't save: ${errText(e)}` });
    } finally {
      setDraft(null);
    }
  }

  return (
    <section className="card sysnotes" aria-labelledby="h-notes">
      <div className="ch"><h2 id="h-notes">Notes</h2></div>
      {!s ? (
        <SettingsPending rows={3} />
      ) : (
        <dl className="kv">
          <dt id="set-notes-l">Note for each recording</dt>
          <dd className="nsw">
            <Switch id="set-notes" checked={on} disabled={draft !== null} labelledBy="set-notes-l" describedBy="set-notes-h" onChange={(v) => void toggle({ notes_auto_create: v })} />
            <span id="set-notes-h" className="sub">
              Recordings you make, upload or import from a link get a note (links → Videos, the rest → Meetings). Dictation, API, MCP and
              Home Assistant never do. Older recordings: <b>Add to notes</b> on their page.
            </span>
            {err?.k === "notes_auto_create" && <span className="msg bad" role="alert">{err.msg}</span>}
          </dd>
          <dt id="set-draft-l">Draft my notes automatically</dt>
          <dd className="nsw">
            <Switch id="set-draft" checked={drafting} disabled={draft !== null} labelledBy="set-draft-l" describedBy="set-draft-h" onChange={(v) => void toggle({ notes_auto_draft: v })} />
            <span id="set-draft-h" className="sub">
              After a recording, your notes and to-dos are drafted from your own lines — only when your voice is matched (65 %+ or This is me).
              A note you already wrote in gets only the to-dos, at the end. A cloud text model is used only while cloud is allowed.
            </span>
            {err?.k === "notes_auto_draft" && <span className="msg bad" role="alert">{err.msg}</span>}
          </dd>
          {s.note_templates && <TemplatesRow list={s.note_templates} />}
          <PastRow />
          <dt>Trash</dt>
          <dd><span>30 days</span><span className="sub">then deleted for good</span></dd>
          <dt>Where notes live</dt>
          <dd>
            <a href={hrefFor.notes}>Open Notes</a>
            {count && <span className="sub">{plural(count.notes, "note")} · {plural(count.folders, "folder")}</span>}
          </dd>
        </dl>
      )}
    </section>
  );
}
