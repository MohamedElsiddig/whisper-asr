import { forwardRef, useEffect, useId, useImperativeHandle, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useStore } from "../api/store";
import type { Consent, Lang, ModelKey } from "../api/types";
import { ACCEPT_AUDIO, ACCEPT_RE, FALLBACK, FORMATS_LABEL } from "../lib/constants";
import { fmtBytes, fmtLimit } from "../lib/format";
import { useMediaQuery } from "../lib/media";
import { startUpload, useUpload } from "../lib/upload";
import { readRecMode, saveRecMode, supportsCallAudio, type RecMode } from "../lib/recorder";
import { useRecorderCtx } from "../lib/RecorderContext";
import { Icon } from "./Icons";
import { RecorderPanel } from "./Recorder";
import { EventLink } from "./EventLink";
import { MicPicker } from "./MicPicker";
import { defaultWorker, jobDefaultCloud, WorkerSelect } from "./Workers";
import { PrivacyNote } from "./Cloud";
import { cloudOptionNote, cloudUsable, fmtUsdHour, isCloud, providerLabel, providerOf, useCloudCatalogue } from "../lib/cloud";
import { LiveModelSeg, liveModelHint, ModelSelect, parakeetLiveHint } from "./Models";
import { COHERE, COHERE_ID, fallbackOf, isEnglishOnly, isInstalled, isOffered, MODELS, setupMissing, turboArJobUsable, useWorkerModels } from "../lib/models";
import { TURBO_AR, TURBO_AR_NAME, TURBO_AR_NO_WORDS, turboArPick, turboArRefusalText } from "../lib/turboAr";
import { dropNoteTarget, hrefFor, useRoute } from "../lib/router";
import { dirOf, useNote } from "./NoteBar";
import { isLinux, useHostPlatform } from "../lib/platform";
import { isQuietTake } from "../lib/quiet";
import { api } from "../api/client";
import { setSettings } from "../api/store";
import { QuietHint } from "./Quiet";
import { LatencySeg, LivePanel, LiveReason, LiveSwitch, MarksStrip, SubsHint, SubsSwitch } from "./Live";
import { LinkDialog } from "./LinkDialog";
import { useDialogKeys } from "./Speakers";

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

/** #79-8 A (owner, 11 Nov): the one-time recording notice, verbatim EN + AR; the language follows the browser. */
const CONSENT = navigator.language.toLowerCase().startsWith("ar")
  ? {
      ar: true,
      h: "هل تسجّل أشخاصًا آخرين؟",
      p: "أخبر كل من في المكالمة أو في الغرفة أنك تسجّل، واحصل على موافقتهم قبل البدء. تختلف قوانين التسجيل من بلد لآخر، وفي بعض الأماكن يجب أن يوافق الجميع.",
      l: "هذا تذكير وليس استشارة قانونية. يظهر مرة واحدة، ولا يظهر عند الإملاء.",
      cancel: "إلغاء",
      ok: "فهمت — ابدأ التسجيل",
      line: "تسجّل آخرين؟ أخبرهم واحصل على موافقتهم.",
      again: "تسجّل آخرين مجددًا؟ أخبر الجميع، ومنهم من انضم بعد ذلك.",
    }
  : {
      ar: false,
      h: "Recording other people?",
      p: "Tell everyone on the call or in the room that you're recording, and get their OK before you start. Recording laws differ by country and state — in some places everyone has to agree.",
      l: "A reminder, not legal advice. Shown once; dictation never asks.",
      cancel: "Cancel",
      ok: "I understand — start recording",
      line: "Recording others? Tell them and get their OK.",
      again: "Recording others again? Tell everyone, including anyone who joined since.",
    };

function ConsentDialog({ onCancel, onOk }: { onCancel: () => void; onOk: () => void }) {
  const dlg = useRef<HTMLDivElement>(null);
  useDialogKeys(dlg, onCancel);
  const ar = CONSENT.ar ? { dir: "rtl", lang: "ar" } : {};
  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={onCancel} />
      <div className="li-dlg consdlg" role="alertdialog" aria-modal="true" aria-labelledby="cons-h" aria-describedby="cons-p" ref={dlg} {...ar}>
        <div className="lb">
          <div className="consic"><Icon name="alert" /></div>
          <h3 id="cons-h">{CONSENT.h}</h3>
          <p id="cons-p">{CONSENT.p}</p>
          <p className="legal">{CONSENT.l}</p>
        </div>
        <div className="lf">
          <button type="button" className="btn" onClick={onCancel}>{CONSENT.cancel}</button>
          <button type="button" className="btn primary" onClick={onOk}>{CONSENT.ok}</button>
        </div>
      </div>
    </>,
    document.body,
  );
}

/** "3 terms" — how many names/terms the transcript will be taught, from the one field. */
function termsOf(prompt: string): string {
  const n = prompt.split(/[,،;\n]+/).map((s) => s.trim()).filter(Boolean).length;
  return n === 0 ? "No names" : `${n} ${n === 1 ? "term" : "terms"}`;
}

export const NewTranscription = forwardRef<NewTranscriptionHandle>(function NewTranscription(_, ref) {
  const maxMb = useStore((s) => s.health?.limits.max_upload_mb ?? FALLBACK.maxUploadMb);
  const settings = useStore((s) => s.settings);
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
  // P6 (#67c3): with nothing picked, new transcriptions go to the cloud default when one is set.
  const cloudDef = jobDefaultCloud(workers, settings?.job_default_worker);
  const target = workerId ? workers?.find((w) => w.id === workerId) : cloudDef ?? defaultWorker(workers);
  // #67c2: a cloud worker's model is set on its row; the Model select is not shown (nor sent).
  const cloud = isCloud(target) ? target! : null;
  const cloudP = cloud ? providerLabel(providerOf(cloud)) : "";
  // Review W6: a cloud default without a working key is not a working default — the server refuses new jobs.
  const cloudBroken = !!cloud && !workerId && !cloudUsable(cloud);
  const cloudRegion = useCloudCatalogue(!!cloud).data?.providers?.find((p) => p.id === providerOf(cloud))?.region ?? "US";
  // A picked cloud worker that stops being usable (key cleared or rejected) is un-picked, not silently kept.
  useEffect(() => {
    if (workerId && cloud && !cloudUsable(cloud)) setWorkerId("");
  }, [workerId, cloud]);
  const mlId = useId();
  const cloudPrice = cloud ? fmtUsdHour(cloud.cloud?.usd_per_hour) : null;
  const showModel = !cloud && (!target || target.kind === "native" || !!target.models_capable);
  // #68 (owner, 8 Nov): Turbo · Arabic dialects per job — only when the job's worker lists it and has it downloaded.
  // Auto is Arabic on it (a hint says so); any other language greys it out. The console has no Translate option.
  const arOn = showModel && turboArJobUsable(target);
  const arPicked = arOn && model === TURBO_AR;
  const arState = turboArPick(lang, false);
  /** A pick the language rules out is never swapped for another model: the job is not sent, and this says why. */
  const arBlock = arPicked && arState.off ? turboArRefusalText("language_unsupported") : null;
  const modelOut = showModel && model && (model === TURBO_AR ? arOn : isInstalled(models, model as ModelKey)) ? model : null;
  // The worker changed (or stopped listing / lost the download): the pick goes back to the default, visibly.
  useEffect(() => {
    if (model === TURBO_AR && workers && !arOn) setModel("");
  }, [model, arOn, workers]);
  const [over, setOver] = useState(false);
  const upload = useUpload();
  const uploading = !!upload && !upload.error;
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const pickRef = useRef<HTMLButtonElement>(null);
  const cardRef = useRef<HTMLElement>(null);
  const optsRef = useRef<HTMLButtonElement>(null);
  // D4: the ▾ half of the Record split is what opens the mode menu, so focus goes back to *it* (not the
  // Options disclosure) on every way out.
  const recToggleRef = useRef<HTMLButtonElement>(null);
  const sheetCloseRef = useRef<HTMLButtonElement>(null);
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
  // #79-8 A: shown once ever, before the first call-audio or Live recording (never mic-only without Live, never
  // dictation). Not enforced: unknown (still reading, older server) records straight away.
  const [consent, setConsent] = useState<Consent>();
  const [asking, setAsking] = useState<RecMode | null>(null);
  useEffect(() => {
    let live = true;
    api.consent().then((c) => live && setConsent(c), () => {});
    return () => {
      live = false;
    };
  }, []);
  // #82-2: `#/transcribe?note=<id>` — the next recording, upload or link goes into that note as its next part. The target
  // clears once a job was made with it (lib/upload, LinkDialog), so a refused upload or a denied mic keeps it. A note in
  // Trash is no target.
  const into = useNote(useRoute().noteId).note;
  const tgtNote = into && !into.deleted_at ? into : null;
  const begin = (m: RecMode) =>
    recCtx.start(m === "call" && CALL_OK ? "call" : "mic", { language: lang, prompt: prompt.trim(), workerId: workerId || null, model: modelOut, noteId: tgtNote?.id ?? null });
  const startRec = (m: RecMode) => {
    setError(arBlock);
    if (arBlock) return;
    setRecMenu(false);
    setOptions(false);
    if (consent && !consent.acknowledged_at && ((m === "call" && CALL_OK) || recCtx.liveOn)) setAsking(m);
    else begin(m);
  };
  const acknowledge = () => {
    const m = asking!;
    setAsking(null);
    setConsent({ ...consent!, acknowledged_at: new Date().toISOString() });
    begin(m); // first, inside the click: call audio's screen picker needs the user gesture
    api.acknowledgeConsent().then(setConsent, () => {});
  };
  // Change 52d: the settings drawer / sheet, and the Record ▾ mode menu.
  const [options, setOptions] = useState(false);
  const [recMenu, setRecMenu] = useState(false);
  const phone = useMediaQuery("(max-width: 700px)");
  const menuRef = useRef<HTMLSpanElement>(null);

  useImperativeHandle(ref, () => ({
    focus: () => {
      cardRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      pickRef.current?.focus({ preventScroll: true });
    },
    pickFile: () => fileRef.current?.click(),
    record: (m: RecMode) => {
      cardRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      startRec(m);
    },
  }));

  // Close the ▾ menu on an outside click or Escape, like every other menu in the app. Focus returns to the
  // ▾ toggle that opened it: on Escape always, and on an outside click when the click landed on nothing
  // focusable (a control the owner clicked keeps its own focus — that is where they are going).
  useEffect(() => {
    if (!recMenu) return;
    const f = (e: MouseEvent) => {
      if (menuRef.current?.contains(e.target as Node)) return;
      setRecMenu(false);
      const target = e.target as HTMLElement | null;
      // A click on a focusable control gives that control focus — that is where the owner is going. A click
      // on empty page gives focus to <body>, so hand it back to the ▾ toggle *after* the browser's own
      // default action has run (focusing synchronously would be undone by it).
      if (target?.closest("a,button,input,select,textarea,[tabindex]")) return;
      window.setTimeout(() => recToggleRef.current?.focus(), 0);
    };
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setRecMenu(false);
      recToggleRef.current?.focus();
    };
    document.addEventListener("mousedown", f);
    document.addEventListener("keydown", k);
    menuRef.current?.querySelector<HTMLElement>("[role=menuitem]:not(:disabled)")?.focus();
    return () => {
      document.removeEventListener("mousedown", f);
      document.removeEventListener("keydown", k);
    };
  }, [recMenu]);

  // The phone's Options sheet: Escape closes it and focus goes back to the button that opened it.
  useEffect(() => {
    if (!options || !phone) return;
    sheetCloseRef.current?.focus({ preventScroll: true });
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setOptions(false);
      optsRef.current?.focus();
    };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  }, [options, phone]);

  // Owner decision (row 11): the language switch always starts on Auto; settings.default_language does not override it.

  function send(blob: Blob, name: string, source: "upload" | "record", channels: 1 | 2 = 1) {
    setError(null);
    if (arBlock) {
      setError(arBlock);
      return;
    }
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
    startUpload(blob, name, { language: lang, prompt: prompt.trim(), source, workerId: workerId || null, model: modelOut, channels, noteId: tgtNote?.id ?? null });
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

  // ---- the one summary line: what the next job will use, so nothing is hidden silently.
  const langLabel = LANGS.find((l) => l.v === lang)?.label ?? "Auto";
  const workerLabel = target ? `${workerId ? "" : "Default · "}${target.name}${cloud ? " (cloud)" : ""}` : "Default";
  const finalKey = (MODELS[settings?.final_model as ModelKey] ? settings?.final_model : "turbo") as ModelKey;
  // #57c: what the job will ask for — the picked model, else the default for final transcripts.
  const asked: ModelKey | null = showModel ? ((modelOut as ModelKey | null) ?? finalKey) : null;
  const pk = !!asked && isEnglishOnly(asked) && isOffered(models, asked);
  const fb = MODELS[fallbackOf(settings)].label;
  /** English-only routing in words: Auto → "Parakeet v2, else Large-v3", Arabic → the fallback, English → Parakeet. */
  const routed = (k: ModelKey) => (!pk ? MODELS[k].label : lang === "en" ? MODELS[k].label : lang === "auto" ? `${MODELS[k].label}, else ${fb}` : fb);
  const modelLabel = cloud ? cloud.model ?? "Worker's model" : showModel ? (modelOut && MODELS[modelOut as ModelKey] ? routed(modelOut as ModelKey) : `Default · ${routed(finalKey)}`) : "Worker's model";
  // #57g: with English + Parakeet no chunk takes a word list, so the names field says so instead of pretending.
  // #93: Cohere takes no word list; a Final-default Cohere only runs where the worker lists it (a Mac runs Large-v3).
  const coPicked = modelOut === COHERE || (asked === COHERE && !!target?.models?.some((r) => r.id === COHERE_ID));
  const namesOff = (pk && lang === "en") || arPicked || coPicked;
  /** #68: the model has no word list (owner, 7 Nov: Dictionary prompt off for it). */
  const namesWhy = arPicked ? `${TURBO_AR_NAME} can't take a word list` : pk || coPicked ? `${MODELS[asked!].label} can't take a word list` : "";
  const sourceLabel = mode === "call" && CALL_OK ? "Mic + call audio" : "Mic only";
  const pkLive = parakeetLiveHint(models, lang, recCtx.liveModel);
  const liveLabel = recCtx.liveOn ? "Live on" : "Live off";

  // The controls behind Options. The same block is inline on a desktop and inside the phone's sheet.
  const settingsBlock = (
    <>
      <div className="ctl2 optctl">
        <span className="lab" id="lang-lab">Language</span>
        <div className="seg" role="group" aria-labelledby="lang-lab">
          {LANGS.map((l) => (
            <button key={l.v} type="button" aria-pressed={lang === l.v} onClick={() => setLang(l.v)}>
              {l.label}
            </button>
          ))}
        </div>
        <WorkerSelect value={workerId} onChange={setWorkerId} disabled={noSetup} />
        {/* 31c: wide only on Linux — the Mac header layout stays exactly as reviewed in change 26. */}
        {showModel && (
          <ModelSelect
            value={model}
            onChange={setModel}
            disabled={noSetup}
            wide={linux}
            worker={target}
            language={lang}
            describedBy={arPicked && (arState.hint || arState.off) ? "p68-mh" : undefined}
          />
        )}
        {cloud && (
          <span className="wsel cl-mfix">
            <span className="lab" id={mlId}>Model</span>
            <output className="cl-ro" aria-labelledby={mlId} title={`Set on the ${cloud.name} worker (System → Workers)`}>{cloud.model}</output>
          </span>
        )}
        <label className={`field${namesOff ? " p57-off" : ""}`} title={namesOff ? (arPicked ? `Dictionary off: ${TURBO_AR_NO_WORDS}. Pick Large-v3 or Turbo to use names and terms.` : `${namesWhy}. Pick a Whisper model to use names and terms.`) : undefined}>
          <Icon name="tag" />
          <span className="sr">Names and terms</span>
          <input
            type="text"
            placeholder={namesOff ? (arPicked ? `Names & terms — ${TURBO_AR_NO_WORDS}` : `Names & terms — ${MODELS[asked!].label} doesn't use them`) : "Names & terms (helps spelling)"}
            value={prompt}
            readOnly={namesOff}
            aria-describedby={namesOff ? "p57-nn" : undefined}
            onChange={(e) => setPrompt(e.target.value)}
            maxLength={500}
          />
        </label>
      </div>
      {cloudBroken && (
        <p className="cloud-note cl-warn cl-ctlnote" role="alert">
          <Icon name="alert" className="cl-ic" />
          <span>
            <b>{cloud!.name} is the default for new transcriptions, but {cloudOptionNote(cloud!).trim() === "(no key)" ? "it has no API key" : "its API key was rejected"}.</b>{" "}
            New uploads and recordings are refused until it's fixed. <a href={hrefFor.systemTab("workers")}>Fix it in Workers</a>, or pick {defaultWorker(workers)?.name ?? "a local worker"} above.
          </span>
        </p>
      )}
      {cloud && !cloudBroken && (
        <PrivacyNote
          className="cl-ctlnote"
          region={cloudRegion}
          provider={cloudP}
          extra={
            !workerId ? (
              <>
                {cloud.name} is the default for new transcriptions{cloudPrice ? ` · ${cloudPrice} per hour of audio` : ""} · <a href={hrefFor.systemTab("workers")}>Change</a>
              </>
            ) : cloudPrice ? `${cloudPrice} per hour of audio` : undefined
          }
        />
      )}
      {pk && lang === "auto" && (
        <p className="p57-note" role="note">
          <Icon name="alert" />
          <span>
            <b>Auto:</b> English → {MODELS[asked!].label} · anything else → {fb}. <a className="p57-a" href={hrefFor.systemTab("models")}>Change</a>
          </span>
        </p>
      )}
      {pk && lang === "ar" && (
        <p className="p57-note" role="note">
          <Icon name="alert" />
          <span><b>Arabic uses {fb}</b> — {MODELS[asked!].label} is English only.</span>
        </p>
      )}
      {arPicked && arState.hint && (
        <p className="p57-note" role="note">
          <Icon name="alert" />
          <span id="p68-mh"><b>Auto:</b> {arState.hint}</span>
        </p>
      )}
      {arPicked && arState.off && (
        <p className="p57-note p68-off" role="alert">
          <Icon name="alert" />
          <span id="p68-mh"><b>{TURBO_AR_NAME}:</b> {arState.off}.</span>
        </p>
      )}
      {namesOff && (
        <p className="p57-note" role="note">
          <Icon name="alert" />
          <span id="p57-nn">
            <b>Dictionary not used</b> — {arPicked ? `${TURBO_AR_NO_WORDS}. Pick Large-v3 or Turbo if names matter.` : `${namesWhy}. Pick a Whisper model if names matter.`}
          </span>
        </p>
      )}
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
          <span className={`ohint${cloud ? " cl-live" : ""}`}>
            {cloud ? (
              // #67c2 / F21: Live never runs on a cloud worker — only the final transcript goes there.
              <><b>Live stays on {linux ? "this machine" : "This Mac"}</b> — only the final transcript goes to {cloudP}.</>
            ) : recCtx.liveOn ? "Text appears a few seconds behind; the final transcript replaces it when you stop" : "The transcript appears after you stop"}
          </span>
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
            <span className="octl"><LiveModelSeg labelledBy="opt-lmodel" language={lang} hintId="p57-lh" /></span>
            <span className="ohint">
              {liveModelHint(models)}
              {pkLive && <span className="p57-lh" id="p57-lh">{pkLive}</span>}
            </span>
          </div>
        )}
        {recCtx.liveOn && (
          <div className="orow sub">
            <span className="olab" id="opt-subs">English subtitles</span>
            <span className="octl"><SubsSwitch labelledBy="opt-subs" /></span>
            <span className="ohint"><SubsHint /></span>
          </div>
        )}
      </div>
    </>
  );

  return (
    <section className="card newcard" aria-labelledby="h-new" ref={cardRef}>
      <div className="ch">
        <h2 id="h-new">New transcription</h2>
        {!recording && (
          <button
            ref={optsRef}
            type="button"
            className="btn sm optbtn"
            aria-expanded={options}
            aria-controls="nt-opts"
            title="Language, worker, model, names, microphone, source and Live"
            onClick={() => setOptions((o) => !o)}
          >
            Options <Icon name="chev" />
          </button>
        )}
      </div>
      {/* Desktop: the settings open inline under the header. Phone: the shipped bottom sheet, below. */}
      {options && !recording && !phone && (
        <div className="optdrw" id="nt-opts" role="region" aria-label="Options">
          {settingsBlock}
        </div>
      )}
      <div className="body">
        {recording ? (
          <>
            <RecorderPanel rec={{ ...rec, discard: () => void recCtx.discard() }} onStop={stopAndSend} busy={uploading}>
              <EventLink />
            </RecorderPanel>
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
            <h3>Record, upload, or drop a file here</h3>
            <p>{FORMATS_LABEL} &nbsp;—&nbsp; {fmtLimit(maxMb)} max</p>
            {/* Change 52d: one row, one filled primary (Record), and the mode in its ▾. */}
            {tgtNote && (
              <div className="ntgt" role="status">
                <Icon name="notes" />
                <span className="tx">
                  Goes into note <b><bdi {...dirOf(tgtNote.lang)}>{tgtNote.title}</bdi></b> as part {tgtNote.jobs.length + 1}
                  <span className="nt-sub">the next recording, upload or link only</span>
                </span>
                <button type="button" className="btn sm ghost" aria-label="Don't add to this note" onClick={() => dropNoteTarget(true)}><Icon name="x" />Don't add</button>
              </div>
            )}
            <EventLink />
            <div className={`row acts-r${linkOn ? " li-3" : ""}`}>
              <span className="split primary" ref={menuRef}>
                <button ref={pickRef} type="button" className="btn primary recbtn" disabled={uploading} onClick={() => startRec(mode)}>
                  <span className="rdot" aria-hidden="true" />
                  Record
                </button>
                <button
                  ref={recToggleRef}
                  type="button"
                  className="btn primary"
                  aria-label="Recording options: Mic only or Mic + call audio"
                  aria-haspopup="menu"
                  aria-expanded={recMenu}
                  onClick={() => setRecMenu((o) => !o)}
                >
                  <Icon name="chev" />
                </button>
                {recMenu && (
                  <div className="menu up" role="menu" aria-label="Record with">
                    {!CALL_OK && (
                      <div className="mh" role="presentation">
                        <div className="micro">Call audio needs Chrome or Brave</div>
                        <div className="sub2">Mic only still works here.</div>
                        <hr />
                      </div>
                    )}
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        // Choosing closes the menu; the mode starts and the split unmounts, so focus is
                        // handed back here first (never to the Options disclosure).
                        recToggleRef.current?.focus();
                        setMode("mic");
                        startRec("mic");
                      }}
                    >
                      <Icon name="mic" />Mic only<span className="sub">your microphone</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      disabled={!CALL_OK}
                      title={CALL_OK ? undefined : "Call audio needs Chrome or Brave"}
                      onClick={() => {
                        recToggleRef.current?.focus();
                        setMode("call");
                        startRec("call");
                      }}
                    >
                      <Icon name="mic" />Mic + call audio<span className="sub">{CALL_OK ? "you + everyone on the call" : "needs Chrome or Brave"}</span>
                    </button>
                  </div>
                )}
              </span>
              <button type="button" className="btn" disabled={uploading} onClick={() => fileRef.current?.click()}>
                <Icon name="up" />Upload file
              </button>
              {/* Change 36 (approved): a talk, a podcast or a lecture that already lives at a URL */}
              {linkOn && (
                <button ref={linkRef} type="button" className="btn ghost li-open" disabled={uploading} onClick={() => setLinkOpen(true)}>
                  <Icon name="link" />From a link
                </button>
              )}
            </div>
            {consent?.acknowledged_at && (
              <div className="consline" {...(CONSENT.ar ? { dir: "rtl", lang: "ar" } : {})}><Icon name="alert" />{tgtNote ? CONSENT.again : CONSENT.line}</div>
            )}
            {/* One line says what will be used; the details are one disclosure away. */}
            <div className="sum" aria-live="polite">
              <b>{langLabel}</b> · {workerLabel} · {modelLabel} · {termsOf(prompt.trim())} · {sourceLabel} · {liveLabel}
            </div>
            <LiveReason />
            {mode === "call" && CALL_OK ? (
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
      {/* Phone: the same controls in the app's bottom sheet (dialog semantics, Escape, focus returns). */}
      {options &&
        !recording &&
        phone &&
        createPortal(
          <>
            <div className="li-back" onClick={() => { setOptions(false); optsRef.current?.focus(); }} />
            <div className="li-dlg optsheet" role="dialog" aria-modal="true" aria-label="Options" id="nt-opts">
              <div className="lh">
                <h3>Options</h3>
                <button ref={sheetCloseRef} type="button" className="iconbtn" aria-label="Close options" onClick={() => { setOptions(false); optsRef.current?.focus(); }}>
                  <Icon name="x" />
                </button>
              </div>
              <div className="lb">{settingsBlock}</div>
              <div className="lf">
                <span className="li-ver" />
                <button type="button" className="btn" onClick={() => { setOptions(false); optsRef.current?.focus(); }}>Done</button>
              </div>
            </div>
          </>,
          document.body,
        )}
      {asking && (
        <ConsentDialog
          onCancel={() => {
            setAsking(null);
            pickRef.current?.focus();
          }}
          onOk={acknowledge}
        />
      )}
      {linkOpen && (
        <LinkDialog
          language={lang}
          prompt={prompt.trim()}
          workerId={workerId || null}
          model={modelOut}
          noteId={tgtNote?.id ?? null}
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
