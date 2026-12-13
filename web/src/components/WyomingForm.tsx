/**
 * #56d / #56e / #60a / #60c (MU56, approved): the inline Add / Edit listener form (`.wform`, like Workers → Edit).
 * Kind (speech-to-text | text-to-speech), name, port in the published range, language, engine (three cards with the
 * English-only guard; text-to-speech: one read-only engine line per language, #60a) or the voice cards with Play, allowed addresses, Allow any, Dictionary and Keep in History.
 * Writes are POST/PATCH /api/wyoming/listeners; a 422 lands on its field (docs/API-CONTRACT.md "Validation").
 */
import { createContext, useContext, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { VoiceInfo, VoiceModelRow, WorkerInfo, WyKind, WyListener, WyListenerBody, WyOverview } from "../api/types";
import { diskSize, errInfo, freePort, isIpOrCidr, isLan, isParakeetModel, languageDefault, nameError, PARAKEET_MODEL, parakeetCardWhy, portError, portHint, serverFieldError, ttsDefaultEngine, ttsEngineFor, TTS_ENGINE_LABEL, UTMOS, voiceAccent, voicesFor, voiceShort } from "../lib/wyoming";
import { COHERE, COHERE_ID } from "../lib/models";
import { isTurboAr, TURBO_AR, TURBO_AR_NAME, TURBO_AR_SHORT, turboArRow } from "../lib/turboAr";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { RELOADED_TEXT } from "../lib/remoteDraft";

/** #69a: the listener fields a form can clash on, by the API's own key. */
const LF_LABELS: Record<string, string> = {
  name: "Name",
  port: "Port",
  language: "Language",
  model: "Engine",
  engine: "Engine",
  fallback_model: "Fallback",
  voice: "Voice",
  allow: "Allowed addresses",
  allow_any: "Allow any address",
  vocabulary: "Dictionary",
  keep_in_history: "Keep in History",
  worker_id: "Worker",
};

export interface FormSeed {
  type: WyKind;
  name: string;
  port: number;
  language: string;
  model?: string | null;
  voice?: string | null;
  /** #65a: a preset's engine; without it the language default is used (Supertonic S5: one engine per language). */
  engine?: string | null;
  /** P11 S5 (#64j): a Parakeet preset's fallback (`assist_en`: turbo). */
  fallback_model?: string | null;
}

/** W5: the backend accepts aliases; compare on one spelling. `null` stays null (the default model). */
export const normModel = (m: string | null | undefined) =>
  m == null ? null : m === "large-v3-turbo" ? "turbo" : m === "large" ? "large-v3" : isParakeetModel(m) ? PARAKEET_MODEL : isTurboAr(m) ? TURBO_AR : m;

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const I = {
  warn: (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z" /><path d="M12 10v4M12 17h.01" /></svg>
  ),
  stop: (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M8.5 8.5l7 7M15.5 8.5l-7 7" /></svg>
  ),
  tick: <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>,
  x: <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>,
  chev: <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>,
  info: (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>
  ),
  home: (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11 12 4l8 7" /><path d="M6 10v9h12v-9" /><path d="M10 19v-5h4v5" /></svg>
  ),
  lock: (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
  ),
  play: <svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="M7 4.5v15l12.5-7.5Z" /></svg>,
  sq: <svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1.5" /></svg>,
  spk: (
    <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4Z" />
      <path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" />
    </svg>
  ),
};

/** One sample at a time (60c): fetch the fixed sentence from /api/tts/sample, play it, show Stop + progress. */
export function useSamplePlayerImpl() {
  const [playing, setPlaying] = useState<string | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const [pos, setPos] = useState<{ t: number; d: number }>({ t: 0, d: 0 });
  const [err, setErr] = useState<{ key: string; text: string } | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const url = useRef<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  /** S-e: each start (and each stop) takes a token; a late answer or error from an older start changes nothing. */
  const token = useRef(0);
  const stop = () => {
    token.current += 1;
    abort.current?.abort();
    abort.current = null;
    try {
      audio.current?.pause();
    } catch {
      /* jsdom */
    }
    audio.current = null;
    if (url.current) URL.revokeObjectURL?.(url.current);
    url.current = null;
    setPlaying(null);
    setLoading(null);
    setPos({ t: 0, d: 0 });
  };
  useEffect(() => stop, []);
  const start = async (key: string, src: string | ((signal: AbortSignal) => Promise<Blob>)) => {
    stop();
    const tok = token.current;
    setErr(null);
    setLoading(key);
    try {
      let href: string;
      if (typeof src === "string") href = src;
      else {
        const ac = new AbortController();
        abort.current = ac;
        const blob = await src(ac.signal); // W3: Stop while loading aborts the request itself
        if (ac.signal.aborted || tok !== token.current) return;
        href = URL.createObjectURL(blob);
        url.current = href;
      }
      if (tok !== token.current) return;
      abort.current = null;
      const a = new Audio(href);
      audio.current = a;
      a.ontimeupdate = () => setPos({ t: a.currentTime, d: isFinite(a.duration) ? a.duration : 0 });
      a.onended = () => stop();
      setLoading(null);
      setPlaying(key);
      await a.play();
    } catch (e) {
      if ((e as Error)?.name === "AbortError" || tok !== token.current) return;
      stop();
      setErr({ key, text: errText(e) });
    }
  };
  return { playing, loading, pos, err, start, stop };
}
type Player = ReturnType<typeof useSamplePlayerImpl>;
const PlayerCtx = createContext<Player | null>(null);
/** S6: one player for the whole Home Assistant card (the card owns it, so it can stop it on close / tab change). */
export function SamplePlayerProvider({ player, children }: { player: Player; children: React.ReactNode }) {
  return <PlayerCtx.Provider value={player}>{children}</PlayerCtx.Provider>;
}
export function useSamplePlayer(): Player {
  const shared = useContext(PlayerCtx);
  const own = useSamplePlayerImpl();
  return shared ?? own;
}

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/**
 * 60c option A (owner, 30 Oct): one card per voice, each with its own Play. #65b: `voices` are already the engine's
 * voices for the listener's language and `defaultName` is that language's default (tagged and chosen when unset).
 */
export function VoiceCards({ model, voices, value, onChange, sample, canPlay, playHint, name, defaultName, madeOn = "this machine" }: { model: string; voices: VoiceInfo[]; value: string | null; onChange: (v: string) => void; sample: string; canPlay: boolean; playHint: string; name: string; defaultName?: string | null; madeOn?: string }) {
  const pl = useSamplePlayer();
  const uid = useId();
  const def = defaultName ?? voices.find((v) => v.default)?.name ?? voices[0]?.name ?? null;
  const chosen = value && voices.some((v) => v.name === value) ? value : def;
  return (
    <div className="fl ha-wide">
      <span id={`${uid}-vl`}>Default voice <small>· {voices.length > 1 ? `Home Assistant can pick another of the ${voices.length}` : "the only voice for now"}</small></span>
      <div className="tts-voices" role="radiogroup" aria-labelledby={`${uid}-vl`}>
        {voices.map((v) => {
          const on = chosen === v.name;
          const key = `${model}:${v.name}`;
          const isPlaying = pl.playing === key;
          const isLoading = pl.loading === key;
          const short = voiceShort(v.name);
          return (
            <div className={`tts-v${on ? " on" : ""}`} key={v.name}>
              <label>
                <input type="radio" name={name} checked={on} onChange={() => onChange(v.name)} />
                <b>
                  {short}
                  {v.name === def && <span className="tag tts-def">default</span>}
                </b>
                <span className="tts-acc">{voiceAccent(v)}</span>
                <span className="tts-mos">
                  <code>{v.name}</code>
                  {UTMOS[v.name] && (
                    <>
                      {" · "}
                      <span title="Naturalness score from the model's author (UTMOS, out of 5)">UTMOS {UTMOS[v.name]}</span>
                    </>
                  )}
                </span>
              </label>
              <div className="tts-pl">
                {isLoading ? (
                  <button type="button" className="btn sm tts-play" aria-label={`Stop loading the ${short} sample`} onClick={pl.stop}>
                    <span className="spin" aria-hidden="true" />Stop
                  </button>
                ) : isPlaying ? (
                  <>
                    <button type="button" className="btn sm tts-play" aria-pressed="true" aria-label={`Stop the ${short} sample`} onClick={pl.stop}>
                      {I.sq}Stop
                    </button>
                    <span className="pbar" aria-hidden="true"><i style={{ width: `${pl.pos.d ? Math.min(100, (pl.pos.t / pl.pos.d) * 100) : 0}%` }} /></span>
                    <span className="tts-t">{clock(pl.pos.t)} / {clock(pl.pos.d)}</span>
                  </>
                ) : (
                  <button
                    type="button"
                    className="btn sm tts-play"
                    disabled={!canPlay}
                    title={canPlay ? undefined : playHint}
                    aria-label={`Play a sample of ${short}`}
                    onClick={() => void pl.start(key, (signal) => api.voiceSample(model, v.name, signal))}
                  >
                    {I.play}Play
                  </button>
                )}
              </div>
              {pl.err?.key === key && <span className="ferr" role="alert" style={{ padding: "0 10px 8px 34px" }}>{I.warn}{pl.err.text}</span>}
            </div>
          );
        })}
      </div>
      <span className="tts-sample">
        {canPlay ? <>Plays: <q>{sample}</q> · made on {madeOn}, nothing is sent out.</> : playHint}
      </span>
    </div>
  );
}

type Errs = Partial<Record<"name" | "port" | "allow" | "voice" | "form", string>>;

export function ListenerForm({
  editing,
  seed,
  ov,
  voices,
  workers,
  onCancel,
  onSaved,
  onRemoved,
  focus,
  openModels,
  onFollow,
  reloaded = false,
}: {
  /** #69a: the live listener moved (clean form: follow silently; `reload`: the note's Reload). */
  onFollow?: (live: WyListener, reload: boolean) => void;
  /** #69a: this form was just reloaded ("Reloaded · new values shown"). */
  reloaded?: boolean;
  editing: WyListener | null;
  seed: FormSeed | null;
  ov: WyOverview;
  voices: { models: VoiceModelRow[]; sample: { en: string; ar: string } } | null;
  workers: WorkerInfo[];
  onCancel: () => void;
  onSaved: (l: WyListener) => void;
  onRemoved: (id: string) => void;
  focus?: "port" | "allow" | "none" | null;
  openModels: () => void;
}) {
  const uid = useId();
  const ls = ov.listeners;
  const ctx = { range: ov.ports, reserved: ov.reserved_ports, listeners: ls, selfId: editing?.id ?? null };
  const init = editing ?? seed;
  const [kind, setKind] = useState<WyKind>(init?.type ?? "stt");
  const [name, setName] = useState(init?.name ?? "");
  const [port, setPort] = useState(String(init?.port ?? freePort(ctx)));
  const [lang, setLang] = useState(init?.language ?? "en");
  // W5: an existing listener keeps `null` (= the default model) until the owner picks a card; only the display maps
  // null to the Turbo card. A new listener starts on Turbo (what the card shows).
  const [model, setModel] = useState<string | null>(() => {
    if (editing) return editing.type === "stt" ? editing.model : null;
    const dw = workers.find((w) => w.is_default);
    const hasCo = !!dw?.models?.some((r) => r.id === COHERE_ID);
    // Owner, 13 Dec: a new English listener starts on Cohere when the default worker lists it (else Turbo).
    const m = seed?.type === "stt" ? seed.model ?? "turbo" : (init?.language ?? "en") === "en" && hasCo ? COHERE : "turbo";
    // #68: the `assist_ar` preset names turbo-ar; a default worker that doesn't list it gets Large-v3 instead.
    if (isTurboAr(m) && !turboArRow(dw)) return "large-v3";
    return m === COHERE && !hasCo ? "large-v3" : m;
  });
  const shownModel = normModel(model) ?? "turbo";
  // P11 S5 (#64j): Parakeet's fallback, turbo (recommended) or large-v3; there is no "no fallback".
  const [fallback, setFallback] = useState<string>(() => {
    const f = editing ? editing.fallback_model : seed?.fallback_model;
    return f === "large-v3" ? "large-v3" : "turbo";
  });
  const [howOpen, setHowOpen] = useState(false);
  // P6: a listener pinned to a cloud worker (only possible by hand) shows as the default worker, never the cloud id.
  const [worker, setWorker] = useState<string>(() => {
    const id = editing?.worker_id ?? "";
    return id && workers.some((w) => w.id === id && w.kind === "cloud") ? "" : id;
  });
  const [voice, setVoice] = useState<string | null>(init?.voice ?? null);
  // #65a: the text-to-speech engine comes from the listener or the preset, else the language default (en → Paradee).
  // Supertonic S3/S5: an engine that no longer speaks the language (or is retired) opens on the language default.
  const [ttsEngine, setTtsEngine] = useState<string>(() =>
    ttsEngineFor(editing ? (editing.type === "tts" ? editing.engine : null) : seed?.type === "tts" ? seed.engine : null, init?.language ?? "en"),
  );
  const [allow, setAllow] = useState<string[]>(editing?.allow ?? []);
  const [allowIn, setAllowIn] = useState("");
  const [any, setAny] = useState(editing?.allow_any ?? false);
  const [vocab, setVocab] = useState(editing?.vocabulary ?? true);
  const [hist, setHist] = useState(editing?.keep_in_history ?? false);
  const [errs, setErrs] = useState<Errs>({});
  const [busy, setBusy] = useState(false);
  const [confirmRm, setConfirmRm] = useState(false);
  const [confirmAny, setConfirmAny] = useState(false);
  const rmBtn = useRef<HTMLButtonElement>(null);
  const anyBox = useRef<HTMLInputElement>(null);
  const portRef = useRef<HTMLInputElement>(null);
  const allowRef = useRef<HTMLInputElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (focus === "none") return; // #69a: a form that followed a change made elsewhere keeps the page's focus
    (focus === "port" ? portRef : focus === "allow" ? allowRef : nameRef).current?.focus();
  }, [focus]);

  const tts = kind === "tts";
  // W1 (P11 S5): a Parakeet listener is engine "parakeet" with model parakeet-v2 (else 422 bad_model).
  const parakeet = !tts && shownModel === PARAKEET_MODEL;
  const engine = tts ? ttsEngine : parakeet ? "parakeet" : "whisper";
  const rowOf = (e: string) => voices?.models.find((m) => m.engine === e) ?? null;
  const vrow = tts ? rowOf(engine) : null;
  // #65b: only the chosen engine's voices that speak the listener's language; "default" = that language's default.
  const vlist = voicesFor(vrow, lang);
  const vdefault = languageDefault(vrow, lang);
  const chosenVoice = voice && vlist.some((v) => v.name === voice) ? voice : vdefault;
  const lanBind = isLan(ov.bind);
  // BUG-12: never offer a worker that can't run on this host (the builtin "This Mac" on Linux)
  // P6: a listener never runs on a cloud worker (the server answers 422 cloud_not_allowed), so none is offered.
  const enabledWorkers = workers.filter((w) => w.enabled && w.available !== false && w.kind !== "cloud");
  const rowFor = (id: string) => (id ? workers.find((x) => x.id === id) : workers.find((x) => x.is_default)) ?? null;
  /** #68: the chosen worker lists Turbo · Arabic dialects (CUDA, or a Mac with #68): only then is the fourth card shown. */
  const arOn = (id: string) => !!turboArRow(rowFor(id)) || (!!editing && isTurboAr(editing.model) && (editing.worker_id ?? "") === id);
  const arOffered = !tts && arOn(worker);
  /** #93: Cohere Transcribe 2 card only when the chosen worker lists it (or the listener being edited already uses it). */
  const coOn = (id: string) => !!rowFor(id)?.models?.some((r) => r.id === COHERE_ID) || (!!editing && editing.model === "cohere" && (editing.worker_id ?? "") === id);
  // The `assist_ar` preset says large-v3 when the default worker can't run it (an older Mac worker, a cloud worker).
  const arPresetOff = ov.presets.some((p) => p.type === "stt" && p.language === "ar" && normModel(p.model) === "large-v3");

  const setLanguage = (l: string) => {
    if (l === lang) return;
    setLang(l);
    // #65a (owner Q2): English → Arabic is Supertonic 3 (the only one), Arabic → English goes back to Paradee; the voice
    // becomes that language's default, sent explicitly so a PATCH never keeps a voice the new language can't speak.
    if (tts) {
      const e = ttsDefaultEngine(l);
      setTtsEngine(e);
      setVoice(languageDefault(rowOf(e), l));
    } else setVoice(null);
    // 56e: Arabic → Large-v3 (best for Arabic); English-only engines are never selectable for Arabic, so an edited
    // Parakeet listener moves to Large-v3 too.
    // Review S3: a new listener back on English gets its seed again (the English preset is Parakeet + its fallback).
    // #68 (owner: the recommendation): Arabic on a new listener picks Turbo · Arabic dialects when the worker can run it;
    // an edited Turbo · Arabic dialects listener set to English moves to Turbo (it reads Arabic only).
    if (!tts && (!editing || (l !== "en" && shownModel === PARAKEET_MODEL) || (l !== "ar" && shownModel === TURBO_AR))) {
      const seedPk = !editing && l === "en" && seed?.type === "stt" && isParakeetModel(seed.model);
      setModel(l === "ar" ? (!editing && arOffered && !arPresetOff ? TURBO_AR : "large-v3") : seedPk ? PARAKEET_MODEL : !editing && l === "en" && coOn(worker) ? COHERE : "turbo");
      if (seedPk) setFallback(seed?.fallback_model === "large-v3" ? "large-v3" : "turbo");
    }
  };
  const setKindTo = (k: WyKind) => {
    setKind(k);
    setVoice(null);
    // Supertonic S3: Arabic is spoken on every machine (the Mac too), so the language never changes here.
    if (k === "tts") setTtsEngine(ttsDefaultEngine(lang));
    if (!editing && !name.trim()) setName("");
    if (!editing && !port.trim()) setPort(String(freePort(ctx)));
  };

  const addAllow = () => {
    const v = allowIn.trim();
    if (!v) return;
    if (!isIpOrCidr(v)) return setErrs((e) => ({ ...e, allow: `“${v}” is not an IP address or range.` }));
    if (allow.length >= 32) return setErrs((e) => ({ ...e, allow: "Use at most 32 addresses or ranges." }));
    setAllow((a) => (a.includes(v) ? a : [...a, v]));
    setAllowIn("");
    setErrs((e) => ({ ...e, allow: undefined }));
  };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Errs = {};
    const ne = nameError(name, ls, editing?.id);
    if (ne) next.name = ne;
    const pe = portError(port, ctx);
    if (pe) next.port = pe;
    if (allowIn.trim() && !isIpOrCidr(allowIn)) next.allow = `“${allowIn.trim()}” is not an IP address or range.`;
    setErrs(next);
    if (Object.keys(next).length) return;
    const pendingAllow = allowIn.trim() && !allow.includes(allowIn.trim()) ? [...allow, allowIn.trim()] : allow;
    const full: WyListenerBody = {
      name: name.trim(),
      port: Number(port),
      language: lang,
      engine,
      allow: pendingAllow,
      allow_any: any,
      // #65b: a voice the engine can't speak in this language is never sent (it would be 422 bad_voice).
      ...(tts
        ? { voice: voice != null && vrow && !vlist.some((v) => v.name === voice) ? vdefault : voice }
        : { model, ...(parakeet ? { fallback_model: fallback } : {}), worker_id: worker || null, vocabulary: vocab, keep_in_history: hist }),
    };
    let body: WyListenerBody = full;
    if (editing) {
      body = {};
      const cur: Record<string, unknown> = editing as unknown as Record<string, unknown>;
      for (const [k, v] of Object.entries(full)) {
        if (JSON.stringify(cur[k] ?? null) !== JSON.stringify(v ?? null)) (body as Record<string, unknown>)[k] = v;
      }
      // W5: aliases ("large-v3-turbo" = "turbo") and an untouched null default are not a change.
      if ("model" in body && normModel(editing.model) === normModel(model)) delete body.model;
      // #68: model turbo-ar and language ar are always sent together (422 bad_language otherwise), and the Dictionary
      // box is shown but disabled for it, so its stored value is never sent.
      if (!tts && shownModel === TURBO_AR) {
        if ("model" in body || "language" in body) {
          body.model = model;
          body.language = lang;
        }
        delete body.vocabulary;
      }
      // P11 S5: whisper <-> parakeet always sends the engine with its model and fallback (the API resets both otherwise).
      if (!tts && body.engine !== undefined) {
        body.model = model;
        body.fallback_model = parakeet ? fallback : null;
      }
      // #65a: a new engine or language is always sent with its engine and an explicit voice.
      if (tts && (body.engine !== undefined || body.language !== undefined)) {
        body.engine = engine;
        body.voice = chosenVoice;
      }
    } else {
      body = { type: kind, ...full };
      // #68 (W1): the Dictionary box is disabled for Turbo · Arabic dialects, so a new one never sends it either.
      if (!tts && shownModel === TURBO_AR) delete body.vocabulary;
    }
    setBusy(true);
    try {
      const saved = editing ? (Object.keys(body).length ? await api.updateListener(editing.id, body) : editing) : await api.addListener(body);
      setAllowIn("");
      onSaved(saved);
    } catch (err) {
      const f = serverFieldError(err, { range: ov.ports, port: Number(port), name: name.trim(), listeners: ls.filter((l) => l.id !== editing?.id) });
      const key = f.field === "name" || f.field === "port" || f.field === "allow" || f.field === "voice" ? f.field : "form";
      setErrs({ [key]: f.text });
    } finally {
      setBusy(false);
    }
  }

  const closeRm = () => {
    setConfirmRm(false);
    setTimeout(() => rmBtn.current?.focus(), 0);
  };
  const closeAnyConfirm = (yes: boolean) => {
    setConfirmAny(false);
    if (yes) setAny(true);
    setTimeout(() => anyBox.current?.focus(), 0);
  };

  async function remove() {
    if (!editing) return;
    setBusy(true);
    try {
      await api.removeListener(editing.id);
      onRemoved(editing.id);
    } catch (err) {
      setErrs({ form: errInfo(err).text });
      closeRm();
    } finally {
      setBusy(false);
    }
  }

  const nBad = (["name", "port", "allow", "voice"] as const).filter((k) => errs[k]).length;
  const fe = (t?: string, id?: string) => t && <span className="ferr" role="alert" id={id}>{I.warn}{t}</span>;
  // S4: each field names its error (or hint) for screen readers.
  const eid = (k: string) => `${uid}-${k}-e`;
  const en1 = <span className="tag ha-en">English only</span>;
  const ar = lang === "ar";
  const engineCard = ({ id, label, d, tags, off, offWhy, amb }: { id: string; label: string; d: string; tags?: React.ReactNode; off?: boolean; offWhy?: string; amb?: boolean }) => {
    const on = !off && shownModel === id;
    return (
      <label key={id} className={`${on ? "on" : ""}${off ? " off" : ""}`}>
        <input type="radio" name={`${uid}-eng`} checked={on} disabled={off} onChange={() => setModel(id)} />
        <b>{label}{tags}</b>
        <span className={`ha-d${amb && !off ? " amb" : ""}`}>{off ? offWhy : d}</span>
      </label>
    );
  };
  const workerRow = worker ? workers.find((x) => x.id === worker) : workers.find((x) => x.is_default);
  const workerLabel = workerRow?.name ?? "the worker";
  // #64m: while editing a Parakeet listener that can't answer, its card says why in amber (it stays selectable).
  const pkWhy = editing?.engine === "parakeet" && editing.engine_state && !editing.engine_state.ready && (editing.worker_id ?? "") === worker ? parakeetCardWhy(editing.engine_state.reason, workerLabel, workerRow?.kind === "native") : null;
  const fbLabel = fallback === "large-v3" ? "Whisper Large-v3" : "Whisper Turbo";
  // #68b5: Turbo · Arabic dialects is picked but not downloaded on the chosen worker: savable, Large-v3 answers meanwhile.
  const arPicked = arOffered && shownModel === TURBO_AR;
  const arRow = turboArRow(rowFor(worker));
  const arMissing = arOffered && (arRow ? !arRow.present : editing?.engine_state?.reason === "not_downloaded");
  const sizeMb = vrow?.size_bytes ? diskSize(vrow.size_bytes) : null;
  const vstate = vrow?.state;
  const pctOf = (r: typeof vrow) => (r?.download?.total ? Math.min(100, Math.round((r.download.bytes / r.download.total) * 100)) : null);
  const vpct = pctOf(vrow);
  // #65c / Supertonic S3: Supertonic 3 not downloaded / downloading stays savable; the button only opens Voices.
  const vMissing = engine === "supertonic" && (vstate === "absent" || vstate === "downloading");
  const vLabel = vrow?.label ?? TTS_ENGINE_LABEL[engine] ?? engine;
  // W2: the running voice companion predates Supertonic (backend `engines.tts.supertonic.supported === false`).
  const stOld = engine === "supertonic" && ov.engines?.tts?.supertonic?.supported === false;
  const vstateDot =
    vstate === "present" ? <span className="wsdot ok"><span className="dot" />installed</span>
    : vstate === "downloading" ? <span className="wsdot warn"><span className="dot" />downloading{vpct != null ? ` · ${vpct} %` : ""}</span>
    : vstate === "unavailable" ? <span className="wsdot bad"><span className="dot" />not available here</span>
    : vstate ? <span className="wsdot off"><span className="dot" />not downloaded</span>
    : null;

  // #69a: the listener changed (or was removed) elsewhere while this form is open. The form's starting values are
  // the snapshot; "yours" is what differs from it, "theirs" is what the live listener changed since.
  const formVals: Record<string, unknown> = { name, port, language: lang, model, voice, allow, allow_any: any, vocabulary: vocab, keep_in_history: hist, worker_id: worker, engine: ttsEngine, fallback_model: fallback };
  const startVals = useRef(formVals);
  // S5: a new `editing` (the live listener this form follows, or Reload) is applied in place — the same form, focus
  // and scroll stay; only the field values move. The next render's values become the new starting point.
  const seenEditing = useRef(editing);
  const restart = useRef(false);
  if (restart.current) {
    restart.current = false;
    startVals.current = formVals;
  }
  useEffect(() => {
    if (!editing || seenEditing.current === editing) return;
    seenEditing.current = editing;
    const l = editing;
    setName(l.name);
    setPort(String(l.port));
    setLang(l.language);
    setModel(l.type === "stt" ? l.model : null);
    setFallback(l.fallback_model === "large-v3" ? "large-v3" : "turbo");
    setWorker(l.worker_id && workers.some((w) => w.id === l.worker_id && w.kind === "cloud") ? "" : l.worker_id ?? "");
    setVoice(l.voice ?? null);
    setTtsEngine(ttsEngineFor(l.type === "tts" ? l.engine : null, l.language));
    setAllow(l.allow ?? []);
    setAny(l.allow_any ?? false);
    setVocab(l.vocabulary ?? true);
    setHist(l.keep_in_history ?? false);
    if (reloaded) {
      setAllowIn("");
      setErrs({});
    }
    restart.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing]);
  const live = editing ? ov.listeners.find((l) => l.id === editing.id) ?? null : null;
  const sameV = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  const mine = editing ? Object.keys(LF_LABELS).filter((k) => !sameV(formVals[k], startVals.current[k]) || (k === "allow" && !!allowIn.trim())) : [];
  const theirs = editing && live ? Object.keys(LF_LABELS).filter((k) => !sameV((live as unknown as Record<string, unknown>)[k], (editing as unknown as Record<string, unknown>)[k])) : [];
  const removedHere = !!editing && !live;
  const formDirty = mine.length > 0;
  const followRef = useRef(onFollow);
  followRef.current = onFollow;
  const theirsKey = theirs.join();
  useEffect(() => {
    // A clean form takes the new values silently (owner: no highlight).
    if (live && theirsKey && !formDirty && !busy) followRef.current?.(live, false);
  }, [live, theirsKey, formDirty, busy]);
  const uniq = (a: string[]) => [...new Set(a)];
  const theirNames = uniq(theirs.map((k) => LF_LABELS[k]));
  const overlapNames = uniq(theirs.filter((k) => mine.includes(k)).map((k) => LF_LABELS[k]));

  return (
    <form className="wform ha-form" aria-labelledby={`${uid}-h`} noValidate onSubmit={submit}>
      <ChangedElsewhere
        show={!!editing && (removedHere || (formDirty && theirs.length > 0))}
          changed={theirNames}
          overlap={overlapNames}
          removed={removedHere}
          removedText="This listener was removed, so it can't be saved."
          onReload={() => live && onFollow?.(live, true)}
          onClose={onCancel}
          what="this listener"
          noun="fields"
          thing="listener"
        />
      {reloaded && !formDirty && <span className="smsg ok ha-wide" role="status">{RELOADED_TEXT}</span>}
      <div className="ha-h">
        <h3 id={`${uid}-h`}>{editing ? "Edit listener" : "New listener"}</h3>
        <span className="note left" style={{ fontSize: 12, color: "var(--muted)" }}>one listener per Assist pipeline</span>
      </div>
      <div className="fl ha-wide">
        <span id={`${uid}-kd`}>Kind</span>
        <div className="seg" role="group" aria-labelledby={`${uid}-kd`}>
          <button type="button" aria-pressed={!tts} disabled={!!editing && tts} onClick={() => setKindTo("stt")}>Speech-to-text</button>
          <button type="button" aria-pressed={tts} disabled={!!editing && !tts} onClick={() => setKindTo("tts")}>Text-to-speech</button>
        </div>
        <span className="fh">{editing ? "The kind is fixed once a listener exists." : tts ? "Assist speaks its answers with this voice." : "Assist sends what it hears to this listener."}</span>
      </div>
      <label className="fl">
        <span>Name <small>· Home Assistant shows this</small></span>
        <span className={`field${errs.name ? " bad" : ""}`}>
          <input ref={nameRef} value={name} maxLength={60} aria-invalid={!!errs.name} aria-describedby={errs.name ? eid("name") : undefined} placeholder={tts ? "Speak EN" : "Assist EN"} onChange={(e) => { setName(e.target.value); setErrs((x) => ({ ...x, name: undefined, form: undefined })); }} />
        </span>
        {fe(errs.name, eid("name"))}
      </label>
      <label className="fl">
        <span>Port <small>· {ov.ports.from}–{ov.ports.to}</small></span>
        <span className={`field${errs.port ? " bad" : ""}`}>
          <input ref={portRef} className="mono" inputMode="numeric" value={port} aria-invalid={!!errs.port} aria-describedby={eid("port")} onChange={(e) => { setPort(e.target.value); setErrs((x) => ({ ...x, port: undefined, form: undefined })); }} />
        </span>
        {errs.port ? fe(errs.port, eid("port")) : <span className="fh" id={eid("port")}>{portHint(ov.reserved_ports)}</span>}
      </label>
      <div className="fl">
        <span id={`${uid}-lg`}>Language</span>
        <div className="seg" role="group" aria-labelledby={`${uid}-lg`}>
          <button type="button" aria-pressed={!ar} onClick={() => setLanguage("en")}>English</button>
          <button type="button" aria-pressed={ar} onClick={() => setLanguage("ar")}>Arabic</button>
        </div>
        <span className="fh">Home Assistant lists this listener only for {ar ? "Arabic" : "English"} pipelines.</span>
      </div>

      {tts ? (
        <>
          <div className="fl ha-wide">
            <span id={`${uid}-tel`}>Engine</span>
            <div className="tts-eng">
              {/* #60a / Supertonic S5 (owner Q1 = B): one read-only engine line per language, no engine choice. */}
              {engine === "supertonic" ? (
                <span><b>{TTS_ENGINE_LABEL.supertonic}</b> · this machine's processor{sizeMb ? ` · ${sizeMb}` : ""}</span>
              ) : (
                <span><b>Paradee</b> · this machine's CPU{sizeMb ? ` · ${sizeMb}` : ""}</span>
              )}
              {vstateDot}
              <button type="button" className="btn sm ghost tts-open" onClick={openModels}>{vMissing ? "Download in Voices" : "Open Workers & models"}</button>
            </div>
            {stOld && <span className="tts-hint" role="note">Update the voice companion (make tts-up) to use Supertonic 3</span>}
            {vMissing && !stOld && (
              <span className="tts-hint">
                {vrow?.state === "downloading"
                  ? `Downloading on this machine. You can save now; it speaks once the download finishes.`
                  : `Nothing downloads by itself. You can save now; it speaks once ${vLabel} is downloaded.`}
              </span>
            )}
          </div>
          {vrow && vlist.length > 0 ? (
            <VoiceCards
              model={vrow.id}
              voices={vlist}
              defaultName={vdefault}
              madeOn="this machine"
              value={chosenVoice}
              onChange={(v) => setVoice(v)}
              sample={(ar ? voices?.sample.ar : voices?.sample.en) ?? ""}
              canPlay={vrow.state === "present"}
              playHint={vrow.state === "unavailable" ? "Samples need the engine on this machine." : `Download ${vrow.label} first to hear the voices (System → Machines & models → Voices).`}
              name={`${uid}-v`}
            />
          ) : (
            <div className="fl ha-wide"><span>Default voice</span><span className="fh">{voices ? "No voices listed for this engine." : "Loading the voices…"}</span></div>
          )}
          {fe(errs.voice, eid("voice"))}
        </>
      ) : (
        <>
          <div className="fl ha-wide">
            <span>Engine</span>
            <div className="ha-eng" role="radiogroup" aria-label="Engine">
              {engineCard({ id: PARAKEET_MODEL, label: "Parakeet v2", d: pkWhy ?? "fastest for English · no word list", amb: !!pkWhy, tags: en1, off: lang !== "en", offWhy: ar ? "English only: pick Whisper for Arabic" : "English only: set the language to English" })}
              {engineCard({ id: "turbo", label: "Whisper Turbo", d: "fast · GPU · any language" })}
              {engineCard({ id: "large-v3", label: "Whisper Large-v3", d: arOffered ? "most accurate · any language · GPU" : "most accurate · best for Arabic · GPU" })}
              {arOffered &&
                engineCard({
                  id: TURBO_AR,
                  label: TURBO_AR_NAME,
                  d: arMissing ? "not downloaded · Large-v3 answers until it is" : "spoken dialects incl. Sudanese · GPU · no word list",
                  amb: arMissing,
                  tags: <span className="tag ha-en">Arabic only</span>,
                  off: !ar,
                  offWhy: "Arabic only: set the language to Arabic",
                })}
              {!tts && coOn(worker) && engineCard({ id: COHERE, label: "Cohere Transcribe 2", d: "recommended · fewest made-up words · about 0.75 s", off: lang === "auto", offWhy: "Needs a language: pick English or Arabic" })}
            </div>
            {arPicked && arMissing && (
              <div className="p68-hint" role="note">
                <span>{`Nothing downloads by itself. You can save now; Large-v3 answers until ${TURBO_AR_SHORT} is downloaded (3.2 GB, then a minute or so to convert).`}</span>
                <button type="button" className="btn sm ghost" onClick={openModels}>Download in Models</button>
              </div>
            )}
          </div>
          {parakeet && (
            <div className="fl">
              <label htmlFor={`${uid}-fb`}>If Parakeet v2 can't answer</label>
              <select id={`${uid}-fb`} className="sel" value={fallback} aria-describedby={`${uid}-fbh`} onChange={(e) => setFallback(e.target.value)}>
                <option value="turbo">Use Whisper Turbo (recommended)</option>
                <option value="large-v3">Use Whisper Large-v3</option>
              </select>
              <span className="fh" id={`${uid}-fbh`}>
                Answers when Parakeet v2 is too slow or unavailable.{" "}
                <button type="button" className="ha-i" aria-expanded={howOpen} aria-controls={howOpen ? `${uid}-how` : undefined} onClick={() => setHowOpen((o) => !o)}>
                  {I.info}How this works
                </button>
              </span>
            </div>
          )}
          <label className="fl">
            <span>Runs on</span>
            <select
              className="sel"
              value={worker}
              onChange={(e) => {
                const id = e.target.value;
                setWorker(id);
                // #68: a worker that can't run Turbo · Arabic dialects moves the listener to Large-v3 (never a hidden card).
                if (shownModel === TURBO_AR && !arOn(id)) setModel("large-v3");
                if (shownModel === COHERE && !coOn(id)) setModel("turbo");
              }}
            >
              <option value="">Default worker{(() => { const d = workers.find((w) => w.is_default); return d ? ` · ${d.name}` : ""; })()}</option>
              {enabledWorkers.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              {(() => {
                // S10: a listener pinned to a worker that is now disabled (or gone) still shows what it is set to.
                if (!worker || enabledWorkers.some((w) => w.id === worker)) return null;
                const w = workers.find((x) => x.id === worker);
                if (w?.kind === "cloud") return null;
                return <option value={worker}>{w ? `${w.name} (disabled)` : "A removed worker"}</option>;
              })()}
            </select>
            <span className="fh">{parakeet ? "Parakeet v2 and its fallback run here." : arPicked ? (arMissing ? "Large-v3 answers here until the download finishes." : `${TURBO_AR_SHORT} swaps in on the worker's GPU the first time (a few seconds).`) : shownModel === "large-v3" ? "Large-v3 swaps in on the worker's GPU the first time (a few seconds)." : shownModel === COHERE ? "Cohere Transcribe 2 runs on the worker's GPU." : "Turbo answers fastest."}</span>
          </label>
          {parakeet && howOpen && (
            <div className="ha-how" id={`${uid}-how`} role="region" aria-label="How Parakeet v2 and the fallback work">
              <h4>How Parakeet v2 and the fallback work</h4>
              <ul>
                <li><b>Parakeet v2 answers every English command</b> on this listener, straight away. There is no language check, so speak English to it.</li>
                <li>If it is <b>too slow</b> (no answer in 6 s, or 10 s for the first command after it was unloaded) or <b>unavailable</b>, {fbLabel} answers instead, so nothing is lost.</li>
                <li>Home Assistant lists this entry as <b>Parakeet v2 (English)</b>. Last requests show which engine answered and why.</li>
              </ul>
            </div>
          )}
        </>
      )}

      <div className="fl ha-wide">
        <span>Allowed addresses <small>· the devices that may connect (Home Assistant's address)</small></span>
        <div className="ha-allow">
          {allow.map((a) => (
            <span className="chip" key={a}>
              {a}
              <button type="button" aria-label={`Remove ${a}`} onClick={() => setAllow((x) => x.filter((y) => y !== a))}>{I.x}</button>
            </span>
          ))}
          <span className={`field${errs.allow ? " bad" : ""}`}>
            <input
              ref={allowRef}
              className="mono"
              placeholder="IP or range, e.g. 192.168.1.0/24"
              aria-label="Add an address"
              aria-invalid={!!errs.allow}
              aria-describedby={eid("allow")}
              value={allowIn}
              onChange={(e) => { setAllowIn(e.target.value); setErrs((x) => ({ ...x, allow: undefined })); }}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addAllow(); } }}
            />
          </span>
          <button type="button" className="btn sm" onClick={addAllow}>Add</button>
        </div>
        {errs.allow ? fe(errs.allow, eid("allow")) : <span className="fh" id={eid("allow")}>This machine is always allowed, so Test works.{lanBind && !allow.length && !any ? " With Network access on, a listener with no address doesn't start." : ""}</span>}
      </div>
      <div className="fl ha-wide">
        <div className="ha-checks">
          <label className="chk any">
            <input ref={anyBox} type="checkbox" checked={any} onChange={(e) => (e.target.checked ? setConfirmAny(true) : setAny(false))} />
            <span>
              {any ? <b>Allow any address on my network</b> : "Allow any address on my network"}
              <small>{any ? (tts ? "Any device on your network can use this listener." : "Any device on your network can use this listener and get back what it heard.") : "Only on a network you trust. Needed only if Home Assistant's address changes."}</small>
            </span>
          </label>
          {tts ? (
            <div className="tts-note">{I.lock}<span>The text Home Assistant sends is never saved or logged. Last requests keep only its length.</span></div>
          ) : (
            <>
              {arPicked ? (
                // #68 (owner: Dictionary off for this model): shown, disabled, with the reason; the stored value is kept.
                <label className="chk p68-off">
                  <input type="checkbox" checked={arMissing ? vocab : false} disabled readOnly />
                  <span>
                    Use Dictionary terms
                    <small>{arMissing ? `Only while Large-v3 answers. ${TURBO_AR_SHORT} doesn't take a word list.` : `Off: ${TURBO_AR_SHORT} doesn't take a word list. Your setting is kept for the other engines.`}</small>
                  </span>
                </label>
              ) : (
                <label className="chk">
                  <input type="checkbox" checked={vocab} onChange={(e) => setVocab(e.target.checked)} />
                  <span>Use Dictionary terms<small>{parakeet ? "Parakeet v2 can't take a word list — only the Whisper fallback uses it." : shownModel === COHERE ? "Cohere can't take a word list." : "Your names and words are sent as hints to Whisper."}</small></span>
                </label>
              )}
              <label className="chk">
                <input type="checkbox" checked={hist} onChange={(e) => setHist(e.target.checked)} />
                <span>Keep in History<small>Off: commands are not saved. On: each one appears in History with Source “Home Assistant”.</small></span>
              </label>
            </>
          )}
        </div>
      </div>
      {confirmAny && (
        <div
          className="confirm ha-wide"
          role="alertdialog"
          aria-labelledby={`${uid}-any`}
          style={{ margin: 0 }}
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); closeAnyConfirm(false); } }}
        >
          <p id={`${uid}-any`}><b>Anyone on your network will be able to use this listener.</b> Allow?</p>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={() => closeAnyConfirm(false)}>Cancel</button>
            <button type="button" className="btn sm dangerfill" onClick={() => closeAnyConfirm(true)}>Allow any address</button>
          </div>
        </div>
      )}
      {confirmRm && editing && (
        <div className="confirm ha-wide" role="alertdialog" aria-labelledby={`${uid}-rm`} style={{ margin: 0 }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); closeRm(); } }}>
          <p id={`${uid}-rm`}><b>Remove {editing.name}?</b> Home Assistant loses port {editing.port} until you add it again.</p>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={closeRm}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void remove()}>{busy ? "Removing…" : "Remove listener"}</button>
          </div>
        </div>
      )}
      <div className="ha-fbar">
        {editing && !confirmRm && <button ref={rmBtn} type="button" className="btn sm ghost danger ha-rm" onClick={() => setConfirmRm(true)}>Remove listener</button>}
        <span className="sp" role={errs.form ? "alert" : undefined} style={errs.form ? { color: "var(--red)", fontWeight: 500 } : undefined}>
          {errs.form ?? (nBad ? `Fix the ${nBad === 1 ? "field" : `${nBad} fields`} marked in red.` : editing ? "Only this listener restarts when you save." : "Starts listening as soon as you save.")}
        </span>
        <button type="button" className="btn sm ghost" onClick={onCancel}>Cancel</button>
        {removedHere ? (
          <button type="button" className="btn sm" disabled>Save</button>
        ) : (
          <button type="submit" className="btn sm primary" disabled={busy}>{busy ? "Saving…" : editing ? "Save" : "Add listener"}</button>
        )}
      </div>
    </form>
  );
}
