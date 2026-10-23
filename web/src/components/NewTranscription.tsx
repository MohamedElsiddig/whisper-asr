import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { useStore } from "../api/store";
import type { Lang, ModelKey } from "../api/types";
import { ACCEPT_AUDIO, ACCEPT_RE, FALLBACK, FORMATS_LABEL } from "../lib/constants";
import { fmtBytes, fmtLimit } from "../lib/format";
import { startUpload, useUpload } from "../lib/upload";
import { readRecMode, saveRecMode, supportsCallAudio, type RecMode } from "../lib/recorder";
import { useRecorderCtx } from "../lib/RecorderContext";
import { Icon } from "./Icons";
import { RecorderPanel } from "./Recorder";
import { MicPicker } from "./MicPicker";
import { defaultWorker, WorkerSelect } from "./Workers";
import { LiveModelSeg, liveModelHint, ModelSelect } from "./Models";
import { isInstalled, setupMissing, useWorkerModels } from "../lib/models";
import { isLinux, useHostPlatform } from "../lib/platform";
import { isQuietTake } from "../lib/quiet";
import { api } from "../api/client";
import { setSettings } from "../api/store";
import { QuietHint } from "./Quiet";
import { LatencySeg, LivePanel, LiveReason, LiveSwitch, MarksStrip } from "./Live";
import { LinkDialog } from "./LinkDialog";

const LANGS: { v: Lang; label: string }[] = [
  { v: "auto", label: "Auto" },
  { v: "ar", label: "Arabic" },
  { v: "en", label: "English" },
];

export interface NewTranscriptionHandle {
  focus: () => void;
  /** Change 16: "Upload another" opens the picker directly (must run inside the click). */
  pickFile: () => void;
  /** Change 16 menu: Record (mic only) / Record call (mic + call audio), with the current settings. */
  record: (mode: RecMode) => void;
}

const CALL_OK = supportsCallAudio();


export const NewTranscription = forwardRef<NewTranscriptionHandle>(function NewTranscription(_, ref) {
  const maxMb = useStore((s) => s.health?.limits.max_upload_mb ?? FALLBACK.maxUploadMb);
  const [lang, setLang] = useState<Lang>("auto");
  const [prompt, setPrompt] = useState("");
  const [workerId, setWorkerId] = useState("");
  const [model, setModel] = useState(""); // P3.7: "" = the default for final transcripts
  const workers = useStore((s) => s.workers);
  const noSetup = useStore((s) => setupMissing(s.health));
  const models = useWorkerModels();
  const linux = isLinux(useHostPlatform());
  // 31c: the Model select follows the worker, not the platform: a worker that manages its own models (the
  // native MLX worker, or the CUDA worker on Linux) takes a per-request model. Other workers pick their own.
  const target = workerId ? workers?.find((w) => w.id === workerId) : defaultWorker(workers);
  const showModel = !target || target.kind === "native" || !!target.models_capable;
  const modelOut = showModel && model && isInstalled(models, model as ModelKey) ? model : null;
  const [over, setOver] = useState(false);
  const upload = useUpload();
  const uploading = !!upload && !upload.error;
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const chooseRef = useRef<HTMLButtonElement>(null);
  const cardRef = useRef<HTMLElement>(null);
  // P3.8 · S4 (change 36): the third way in. Settings → Link import Off means the button is not drawn.
  const linkOn = useStore((s) => s.settings?.import_enabled !== false);
  const [linkOpen, setLinkOpen] = useState(false);
  const linkRef = useRef<HTMLButtonElement>(null);
  // P3.4: the recorder is app-level (RecorderProvider); this card only renders its controls.
  const recCtx = useRecorderCtx();
  const rec = recCtx.rec;
  const [mode, setModeState] = useState<RecMode>(() => (CALL_OK ? readRecMode() : "mic"));
  const setMode = (m: RecMode) => {
    setModeState(m);
    saveRecMode(m);
  };
  const startRec = (m: RecMode) => {
    setError(null);
    recCtx.start(m === "call" && CALL_OK ? "call" : "mic", { language: lang, prompt: prompt.trim(), workerId: workerId || null, model: modelOut });
  };

  useImperativeHandle(ref, () => ({
    focus: () => {
      cardRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      chooseRef.current?.focus({ preventScroll: true });
    },
    pickFile: () => fileRef.current?.click(),
    record: (m: RecMode) => {
      cardRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      startRec(m);
    },
  }));

  // Owner decision (row 11): the language switch always starts on Auto; settings.default_language does not override it.

  function send(blob: Blob, name: string, source: "upload" | "record", channels: 1 | 2 = 1) {
    setError(null);
    if (blob.size > maxMb * 1024 * 1024) {
      setError(`${name} is ${fmtBytes(blob.size)}; the limit is ${fmtLimit(maxMb)}. Trim it or split it into parts.`);
      return;
    }
    if (blob.size === 0) {
      setError(source === "record" ? "The recording is empty. Check the microphone and try again." : `${name} is empty.`);
      return;
    }
    if (source === "upload" && !ACCEPT_RE.test(name) && !/^(audio|video)\//.test(blob.type)) {
      setError(`${name} isn't a supported format. Use ${FORMATS_LABEL}.`);
      return;
    }
    startUpload(blob, name, { language: lang, prompt: prompt.trim(), source, workerId: workerId || null, model: modelOut, channels });
  }

  function onFiles(files: FileList | null) {
    const f = files?.[0];
    if (f) send(f, f.name, "upload");
  }

  async function stopAndSend() {
    await recCtx.stopAndUpload();
  }

  // The panel also shows Step 2 (share dialog open) in call mode.
  const recording = recCtx.active;

  // P3.8 · S2 (change 34f): a quiet take gets one dismissible line under the recorder — never a banner.
  const settings = useStore((s) => s.settings);
  const quietMode = settings?.quiet_boost ?? "auto";
  const [hintDismissed, setHintDismissed] = useState(false);
  useEffect(() => {
    if (recording) setHintDismissed(false); // a new take gets its own hint
  }, [recording]);
  const showQuietHint = !recording && !hintDismissed && isQuietTake(rec.lastPeakDb, settings);
  async function turnQuietOn() {
    try {
      setSettings(await api.saveSettings({ quiet_boost: "auto" }));
      setHintDismissed(true);
    } catch {
      /* the hint stays until dismissed; the Settings row reports a failed save */
    }
  }

  return (
    <section className="card newcard" aria-labelledby="h-new" ref={cardRef}>
      <div className="ch">
        <h2 id="h-new">New transcription</h2>
        <div className="ctl2">
          <span className="lab" id="lang-lab">Language</span>
          <div className="seg" role="group" aria-labelledby="lang-lab">
            {LANGS.map((l) => (
              <button
                key={l.v}
                type="button"
                aria-pressed={lang === l.v}
                onClick={() => {
                  setLang(l.v);
                }}
              >
                {l.label}
              </button>
            ))}
          </div>
          <WorkerSelect value={workerId} onChange={setWorkerId} disabled={noSetup} />
          {/* 31c: wide only on Linux — the Mac header layout stays exactly as reviewed in change 26. */}
          {showModel && <ModelSelect value={model} onChange={setModel} disabled={noSetup} wide={linux} />}
          <label className="field">
            <Icon name="tag" />
            <span className="sr">Names and terms</span>
            <input type="text" placeholder="Names & terms (helps spelling)" value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={500} />
          </label>
        </div>
      </div>
      <div className="body">
        {recording ? (
          <>
            <RecorderPanel rec={{ ...rec, discard: () => void recCtx.discard() }} onStop={stopAndSend} busy={uploading} />
            <LivePanel />
            <MarksStrip />
          </>
        ) : (
          <div
            className={`dz${over ? " over" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setOver(false);
              if (!uploading) onFiles(e.dataTransfer.files);
            }}
          >
            <div className="ic"><Icon name="up" /></div>
            <h3>Drop a recording here</h3>
            <p>{FORMATS_LABEL} &nbsp;—&nbsp; {fmtLimit(maxMb)} max</p>
            {/* Change 25: actions first; the Record button names the selected mode */}
            <div className={`row acts-r${linkOn ? " li-3" : ""}`}>
              <button ref={chooseRef} type="button" className="btn primary" disabled={uploading} onClick={() => fileRef.current?.click()}>Choose file</button>
              <button type="button" className="btn recbtn" disabled={uploading} onClick={() => startRec(mode)}>
                <span className="rdot" aria-hidden="true" />
                {mode === "call" && CALL_OK ? "Record call" : "Record"}
              </button>
              {/* Change 36 (approved): a talk, a podcast or a lecture that already lives at a URL */}
              {linkOn && (
                <button ref={linkRef} type="button" className="btn ghost li-open" disabled={uploading} onClick={() => setLinkOpen(true)}>
                  <Icon name="link" />From a link
                </button>
              )}
            </div>
            {/* …then the recording options as labelled rows with hints */}
            <div className="ropts" role="group" aria-label="Recording options">
              {/* Change 27b: which microphone is You (remembered) */}
              <div className="orow">
                <span className="olab" id="opt-mic">Microphone</span>
                <span className="octl"><MicPicker variant="select" labelledBy="opt-mic" /></span>
                <span className="ohint">Pick the mic you speak into; also used for the You track</span>
              </div>
              <div className="orow">
                <span className="olab" id="opt-src">Source</span>
                <span className="octl">
                  <div className="seg sm" role="group" aria-labelledby="opt-src">
                    <button type="button" aria-pressed={mode === "mic"} onClick={() => setMode("mic")}>Mic only</button>
                    <button type="button" aria-pressed={mode === "call"} onClick={() => setMode("call")} disabled={!CALL_OK} title={CALL_OK ? undefined : "Call audio needs Chrome or Brave"}>
                      Mic + call audio
                    </button>
                  </div>
                </span>
                <span className="ohint">{mode === "call" && CALL_OK ? "Your mic + everyone on the call (Slack, Meet, Teams…)" : "Only your microphone"}</span>
              </div>
              <div className="orow">
                <span className="olab" id="opt-live">Live transcript</span>
                <span className="octl"><LiveSwitch stateText labelledBy="opt-live" /></span>
                <span className="ohint">{recCtx.liveOn ? "Text appears a few seconds behind; the final transcript replaces it when you stop" : "The transcript appears after you stop"}</span>
              </div>
              {recCtx.liveOn && (
                <div className="orow sub">
                  <span className="olab" id="opt-lat">Live speed</span>
                  <span className="octl"><LatencySeg labelledBy="opt-lat" /></span>
                  <span className="ohint">Faster ~3 s · Balanced ~5 s · Accurate ~8 s, best live text</span>
                </div>
              )}
              {recCtx.liveOn && (
                <div className="orow sub">
                  <span className="olab" id="opt-lmodel">Live model</span>
                  <span className="octl"><LiveModelSeg labelledBy="opt-lmodel" /></span>
                  <span className="ohint">{liveModelHint(models)}</span>
                </div>
              )}
            </div>
            <LiveReason />
            {!CALL_OK ? (
              <div className="unsup"><Icon name="alert" /><span>Call audio needs Chrome or Brave. Mic only still works here.</span></div>
            ) : mode === "call" ? (
              <div className="callhint"><Icon name="alert" /><span>Chrome will ask to share your screen. Pick <b>Entire screen</b> and turn on <b>Share system audio</b>. Only audio is recorded. Use headphones to avoid echo.</span></div>
            ) : null}
            {rec.st.notice && <p className="note-msg" role="status">{rec.st.notice}</p>}
            {(error || rec.error || recCtx.uploadError) && (
              <p className="err" role="alert">{error || rec.error || recCtx.uploadError}</p>
            )}
            <input
              ref={fileRef}
              type="file"
              accept={ACCEPT_AUDIO}
              hidden
              onChange={(e) => {
                onFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </div>
        )}
        {showQuietHint && <QuietHint mode={quietMode} onTurnOn={() => void turnQuietOn()} onDismiss={() => setHintDismissed(true)} />}
      </div>
      {linkOpen && (
        <LinkDialog
          language={lang}
          prompt={prompt.trim()}
          workerId={workerId || null}
          model={modelOut}
          onClose={() => {
            setLinkOpen(false);
            // Focus goes back to the control that opened the dialog, not to the top of the page.
            linkRef.current?.focus();
          }}
        />
      )}
    </section>
  );
});
