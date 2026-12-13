import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { getState, loadSettings, onResidency, pollResidency, setSettings, useStore } from "../api/store";
import type { CustomAddInput, TextModelPatch, TextModelProbe, TextModelSource, TextModelState, TextModelTest, ThinkingLevel, ThinkingTask } from "../api/types";
import { Icon } from "./Icons";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { DEFER, useChange } from "../api/changes";
import { RELOADED_TEXT, useRemoteDraft } from "../lib/remoteDraft";
import { useKeyCheck } from "../lib/keys";
import { lmTokenRunner } from "../lib/keyCheck";
import { KeyStatus } from "./KeyStatus";
import { AddModelDialog } from "./AddModelDialog";
import { GpuSharing } from "./GpuSharing";
import { useTileReport } from "./SystemLayout";
import { SkeletonRows, SysEmpty, SysError } from "./SysStates";
import { ModelCombo, type ComboData } from "./ModelPicker";
import { relTime } from "../lib/format";
import { useHostPlatform } from "../lib/platform";
import { isInstalled, useWorkerModels } from "../lib/models";
import {
  DOT_WORD,
  SOURCE_IDS,
  THINKING_LEVELS,
  THINKING_TASKS,
  contextLabel,
  cloudProvider,
  lmStudioTempHint,
  modelMeta,
  normaliseProbe,
  cloudLabel,
  normaliseState,
  pillFor,
  probeErrorText,
  probeModels,
  secLabel,
  sourceDot,
  sourceInfo,
  type TextModelFull,
} from "../lib/textmodel";
import {
  BUILTIN_PATCH_KEYS,
  activeContext,
  addedRow,
  builtinFromResponse,
  canDownload,
  chipFor,
  contextChoices,
  contextNote,
  ctxCustomLabel,
  ctxFit,
  ctxInRange,
  ctxLabel,
  ctxRange,
  ctxRangeSentence,
  ctxRangeText,
  ctxRefusalText,
  ctxOptionLabel,
  customBudget,
  customFacts,
  customGroup,
  distillNote,
  downloadFailure,
  downloadLine,
  downloadPercent,
  downloadPhase,
  downloadUnavailableNote,
  freedLabel,
  gpuLabel,
  isResident,
  isVramShort,
  looksLikeTextState,
  memWord,
  migrationLine,
  modelFacts,
  modelMissingLine,
  modelStatusWord,
  normaliseBuiltin,
  optionLabel,
  primaryModel,
  reasonLines,
  residentCostLine,
  runningContext,
  runtimeErrorText,
  runtimeWord,
  savedRow,
  stemLabel,
  unavailableReason,
  verdictLine,
  whisperLine,
  type BuiltinPatch,
  type BuiltinState,
} from "../lib/vram";
import { builtinCancelDownload, builtinDownload, builtinTest, customAdd, customRemove, normaliseTest } from "../lib/builtin";
import type { AddCard } from "../lib/addModel";

/**
 * Design change 37 (approved): the **Text model** card on System → Text model. One source at a time
 * (LM Studio · Ollama · Built-in · Cloud); saves on change, like the Vocabulary card beside it.
 *
 * `GET /api/textmodel` on mount makes no request to any model. Detection (`/models`) is asked for the two
 * local sources and, when selected, the built-in — never the cloud on page load (that would use the owner's
 * provider key, exactly what the app avoids elsewhere). `Test` is the only call that costs anything.
 */

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** A plain JSON object — an error body the panel can read fields from, never an array or a string. */
const isRec = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

function Dot({ state }: { state: "ok" | "off" | "na" }) {
  return <span className={`tmdot ${state}`} aria-hidden="true" />;
}

function StatusLine({ on, checking }: { on: boolean; checking?: boolean }) {
  if (checking)
    return (
      <span className="tmst off">
        <Dot state="off" />
        Checking…
      </span>
    );
  return (
    <span className={`tmst${on ? "" : " off"}`}>
      <Dot state={on ? "ok" : "off"} />
      {on ? "Running" : "Not running"}
    </span>
  );
}

function Note({ title, children, links }: { title: string; children: React.ReactNode; links?: React.ReactNode }) {
  return (
    <div className="tmnote">
      <Icon name="alert" />
      <div>
        <b>{title}</b>
        {children}
        {links && <div className="tmlinks">{links}</div>}
      </div>
    </div>
  );
}

/**
 * The PUT answers with the whole state, not Settings: publish the text-model fields to the store so other
 * screens (the job's Clean up, which must know a cloud source needs a confirm) see the change immediately.
 */
function syncSettings(s: TextModelState) {
  const cur = getState().settings;
  if (cur) {
    setSettings({
      ...cur,
      text_model_source: s.source,
      text_model_name: s.model,
      text_model_provider_id: s.provider_id,
      text_model_cloud_allowed: s.cloud_allowed,
      cleanup_auto: s.cleanup_auto,
    });
  } else {
    void loadSettings();
  }
}

/** #69a: the Text model fields a draft can clash on. */
const TM_FIELDS = { base_url: "Base URL" } as const;

export function TextModelCard() {
  const settings = useStore((s) => s.settings);
  const providers = useStore((s) => s.providers);
  const health = useStore((s) => s.health);
  const platform = useHostPlatform();
  const largeInstalled = isInstalled(useWorkerModels(), "large-v3");
  const [state, setState] = useState<TextModelFull | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [reload, setReload] = useState(0);
  const [probes, setProbes] = useState<Partial<Record<TextModelSource, TextModelProbe>>>({});
  const probeRef = useRef<Partial<Record<TextModelSource, TextModelProbe>>>({});
  const [probing, setProbing] = useState<Partial<Record<TextModelSource, boolean>>>({});
  const [probeErr, setProbeErr] = useState<Partial<Record<TextModelSource, string>>>({});
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  busyRef.current = busy;
  const [testing, setTesting] = useState(false);
  const [tested, setTested] = useState<TextModelTest | null>(null);
  /** Change 37 follow-up: a cloud Test sends a line to the provider, so it asks first. */
  const [testConfirm, setTestConfirm] = useState(false);
  /** The Base URL being edited (LM Studio/Ollama may run on another machine); null = show the saved one. */
  const [baseDraft, setBaseDraft] = useState<{ source: TextModelSource; value: string } | null>(null);
  /**
   * Saves run one at a time (review W1). A Base URL commit and a model pick can overlap, and two PUTs in
   * flight together land in whatever order the network gives them — the slower answer then reverts the save
   * that already succeeded. Each call takes a ticket, and only the newest answer settles `busy` or rolls back.
   */
  const saveChain = useRef<Promise<boolean>>(Promise.resolve(true));
  const saveTicket = useRef(0);
  const saveLatest = useRef(0);
  /** The tail of that chain, so a source click can wait for the save instead of racing it. */
  const inFlight = useRef<Promise<boolean> | null>(null);
  /** Base URL commits queue too: a second edit must not be dropped while the first save is in flight. */
  const commitChain = useRef<Promise<void>>(Promise.resolve());
  /** The Base URL a commit is already queued for — a blur and a source click both ask for it, once. */
  const committingValue = useRef<string | null>(null);
  /** The stale-model clear is attempted once per (source, model, URL, probe); a failure waits for a Refresh. */
  const modelClears = useRef<string>("");
  const [saveErr, setSaveErr] = useState<{ patch: TextModelPatch; text: string } | null>(null);
  /** #56n4: the LM Studio token being typed. Never pre-filled: the API only says whether one is saved. */
  const [tokenDraft, setTokenDraft] = useState("");
  /** #69a: "Reloaded · new values shown" after the Base URL note's Reload. */
  const [baseReloaded, setBaseReloaded] = useState(false);
  const [tokenSaving, setTokenSaving] = useState(false);
  /** Review S2: why the last token save was refused, on the field itself (never the token). */
  const [tokenErr, setTokenErr] = useState("");
  /** The last save's own sentence, so the Built-in panel can show `quiet` failures in its own row. */
  const lastSaveError = useRef<string | null>(null);
  /** 47g: the same failure's status and parsed body — a worker 507's numbers and message, never a bare code. */
  const lastSaveFailure = useRef<{ status: number; message: string; body: Record<string, unknown> | null } | null>(null);
  const alive = useRef(true);
  /** When this card last read `/api/textmodel` itself: its own answer is fresher than a residency beat. */
  const lastOwnRead = useRef(0);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const probe = useCallback(async (src: TextModelSource, refresh = false) => {
    if (!refresh && probeRef.current[src]) return;
    setProbing((p) => ({ ...p, [src]: true }));
    setProbeErr((e) => ({ ...e, [src]: undefined }));
    try {
      const p = normaliseProbe(await api.textModelModels(src, refresh));
      if (!alive.current || !p) return;
      probeRef.current = { ...probeRef.current, [src]: p };
      setProbes(probeRef.current);
    } catch (e) {
      if (alive.current) setProbeErr((x) => ({ ...x, [src]: errText(e) }));
    } finally {
      if (alive.current) setProbing((p) => ({ ...p, [src]: false }));
    }
  }, []);

  useEffect(() => {
    let live = true;
    setStatus("loading");
    api
      .textModel()
      .then((raw) => {
        if (!live) return;
        const next = normaliseState(raw, settings, platform);
        setState(next);
        setStatus("ready");
        // The two local dots (localhost only, cached 60 s on the server). Built-in needs no probe: change 44
        // puts its whole card state in `builtin`, so opening the tab still makes one request.
        void probe("lmstudio");
        void probe("ollama");
      })
      .catch(() => live && setStatus("error"));
    return () => {
      live = false;
    };
    // `settings` is only the fallback shape; a settings refresh must not re-run detection on its own.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reload, platform, probe]);

  const source: TextModelSource = state?.source ?? "lmstudio";
  const probeNow = probes[source];

  /**
   * Save on change: `PUT /api/textmodel` answers with the whole state, so it replaces the local one.
   * Resolves `true` only when the server took the patch. Saves are serialised through `saveChain`, so the
   * call order is the request order no matter how slow each answer is.
   *
   * Change 44: the Built-in panel's fields ride the same PUT. They live inside `builtin`, so the rollback
   * snapshot is the whole block; `quiet` keeps the card's own error line (the panel shows the sentence,
   * e.g. the 7B 409) instead of the generic "Couldn't save the text model." bar.
   */
  function save(
    patch: TextModelPatch & BuiltinPatch,
    optimistic?: Partial<TextModelFull>,
    quiet = false,
  ): Promise<boolean> {
    if (!state) return Promise.resolve(false);
    const prevSource = state.source;
    // What this patch replaces, captured before the optimistic update: a failed save puts back only its own
    // fields, so an older save that already succeeded is never reverted by a newer one that failed.
    const before: Partial<TextModelFull> = {};
    if (BUILTIN_PATCH_KEYS.some((k) => k in patch)) before.builtin = state.builtin;
    for (const key of Object.keys(patch)) {
      if (BUILTIN_PATCH_KEYS.some((k) => k === key)) continue;
      (before as Record<string, unknown>)[key] = (state as unknown as Record<string, unknown>)[key];
    }
    const ticket = ++saveTicket.current;
    saveLatest.current = ticket;
    if (optimistic) setState((cur) => (cur ? { ...cur, ...optimistic } : cur));
    setSaveErr(null);
    lastSaveError.current = null;
    lastSaveFailure.current = null;
    setTested(null);
    setBusy(true);
    const run = saveChain.current.then(async (): Promise<boolean> => {
      if (!alive.current) return false;
      try {
        const next = await api.saveTextModel(patch);
        if (!alive.current) return false;
        const st = normaliseState(next, null, platform);
        setState(st);
        syncSettings(st);
        // The new source has its own URL: detection must follow it, not the previous source's probe.
        if (st.source !== prevSource && st.source !== "cloud" && st.source !== "builtin") void probe(st.source, true);
        return true;
      } catch (e) {
        if (!alive.current) return false;
        lastSaveError.current = errText(e);
        lastSaveFailure.current =
          e instanceof ApiError
            ? { status: e.status, message: e.message, body: isRec(e.body) ? e.body : null }
            : null;
        // A superseded save never puts its old value back: the newer answer is what the card shows.
        if (ticket === saveLatest.current) setState((cur) => (cur ? { ...cur, ...before } : cur));
        if (!quiet) setSaveErr({ patch, text: `Couldn't save the text model. ${lastSaveError.current}` });
        return false;
      } finally {
        if (alive.current && ticket === saveLatest.current) setBusy(false);
      }
    });
    saveChain.current = run.catch(() => false);
    inFlight.current = saveChain.current;
    return run;
  }

  /** A Built-in change → the same serialised PUT; resolves the sentence to show when it was refused. */
  async function saveBuiltin(patch: BuiltinPatch, optimistic?: Partial<BuiltinState>): Promise<string | null> {
    const b = state?.builtin;
    if (!b) return "The built-in model is not available on this card.";
    const ok = await save(patch, optimistic ? { builtin: { ...b, ...optimistic } } : undefined, true);
    return ok ? null : (lastSaveError.current ?? "Couldn't save the built-in model.");
  }

  /**
   * 47g: the Context row's typed value. Same serialised PUT, but the answer keeps the status and the body —
   * a 507's sentence and numbers are what the panel offers both ways out with, and a 422 stays a field error.
   */
  async function saveCtx(nCtx: number): Promise<CtxSaveResult> {
    const b = state?.builtin;
    if (!b) return { ok: false, status: null, message: "The built-in model is not available on this card.", body: null };
    const ok = await save({ builtin_n_ctx: nCtx }, { builtin: { ...b, nCtxSaved: nCtx } }, true);
    if (ok) return { ok: true, status: null, message: null, body: null };
    const f = lastSaveFailure.current;
    return {
      ok: false,
      status: f?.status ?? null,
      message: f?.message ?? lastSaveError.current,
      body: f?.body ?? null,
    };
  }

  /** Re-read the card's own state, without the loading state or a probe (Refresh / download progress). */
  const refreshState = useCallback(async () => {
    try {
      const raw = await api.textModel();
      if (!alive.current) return;
      lastOwnRead.current = Date.now();
      const st = normaliseState(raw, null, platform);
      setState(st);
      syncSettings(st);
    } catch {
      /* keep the last good state: Refresh is a re-read, not a reset */
    }
  }, [platform]);

  /**
   * 26 Oct 2026 (owner: no refresh): this card keeps its own copy of `/api/textmodel`, so a model swapped by the
   * **worker** — a transcription evicting the clean-up model, a clean-up run loading it back — left Loaded /
   * Not loaded wrong until the tab was reopened. The store's residency beat (an action, or a job starting)
   * re-reads it. A beat right after this card's own read is skipped: that answer is the fresher one.
   */
  const residencyRead = useRef(false);
  useEffect(
    () =>
      onResidency(() => {
        if (Date.now() - lastOwnRead.current < 600) return;
        if (residencyRead.current) return; // one read in flight is enough
        residencyRead.current = true;
        void refreshState().finally(() => {
          residencyRead.current = false;
        });
      }),
    [refreshState],
  );

  // #69: the text model changed elsewhere (source, model, URL, the built-in model's download or residency). One read,
  // never over a save in flight (its answer is the fresher one); a Base URL being typed is kept (see `tmDraft`).
  useChange("textmodel", () => (busyRef.current ? DEFER : refreshState()), { skipOwn: true });

  /**
   * Download / cancel: the route answers with the state or the block; otherwise the card re-reads. A failure
   * resolves its sentence (the panel shows it on its own line, never a generic banner).
   */
  async function runBuiltinAction(run: () => Promise<unknown>): Promise<string | null> {
    try {
      const raw = await run();
      if (!alive.current) return null;
      // This answer is the fresher one: a residency beat must not re-read over it.
      lastOwnRead.current = Date.now();
      if (looksLikeTextState(raw)) {
        const st = normaliseState(raw, null, platform);
        setState(st);
        syncSettings(st);
      } else {
        // A route may answer with the `builtin` block alone: merge it, never replace the card's source.
        const b = builtinFromResponse(raw);
        if (b) setState((cur) => (cur ? { ...cur, builtin: b } : cur));
        else await refreshState();
      }
      return null;
    } catch (e) {
      return errText(e);
    }
  }

  /** Refresh in the card header: Built-in re-reads its block, the local sources re-detect their address. */
  function refreshNow() {
    setTested(null);
    if (source === "builtin") {
      void refreshState();
      return;
    }
    setReload((n) => n + 1);
    void probe(source, true);
  }

  /** True while the Base URL holds an edit that differs from what is saved. */
  const baseDirty = () =>
    !!baseDraft && baseDraft.source === source && !!baseDraft.value.trim() && baseDraft.value.trim() !== (state?.base_url ?? "");

  async function pickSource(id: TextModelSource) {
    if (!state || id === state.source) return;
    setTestConfirm(false);
    // A click on a source while the Base URL is being edited must not be swallowed by that save: finish
    // the edit, then switch. Only the source is sent — the backend keeps one saved Base URL per local
    // source (text_model_base_urls), so a LAN address survives switching away and back.
    if (baseDirty()) await commitBase();
    if (inFlight.current) await inFlight.current;
    // Never carry another source's model id under a local server. If the target's list is already known
    // and does not contain it, clear it in the same save; otherwise the probe effect below clears it.
    const patch: TextModelPatch = { source: id };
    const listed = probes[id]?.running && probes[id]!.models.some((m) => m.id === state.model);
    if ((id === "lmstudio" || id === "ollama") && state.model && probes[id]?.running && !listed) patch.model = "";
    await save(patch, patch.model === "" ? { source: id, model: "" } : { source: id });
  }

  const baseValue = baseDraft?.source === source ? baseDraft.value : (state?.base_url ?? probeNow?.base_url ?? "");
  // #69a: the Base URL being typed while the saved one changed elsewhere. Your draft stays; Enter saves it, Reload
  // drops it (a blur no longer saves over the other value while the note is up).
  const tmServer = state ? { source: state.source, base_url: state.base_url ?? "" } : null;
  const tmDraft = useRemoteDraft(tmServer, baseDraft?.source === source, { fields: TM_FIELDS, edited: ["base_url"] });
  // This card's own save (optimistic, then its answer) is not "elsewhere": no note while one is queued or running.
  const baseClash = !busy && committingValue.current === null && tmDraft.changed.length > 0;
  const reloadBase = () => {
    committingValue.current = null;
    tmDraft.reload();
    setBaseDraft(null);
    setBaseReloaded(true);
  };

  /**
   * Save an edited Base URL, drop the probe that belonged to the old one, and detect the new address.
   * Commits queue (a second edit is not dropped while the first save is in flight), the same value is only
   * queued once (a blur and a source click both ask), and a failed save keeps the typed draft so the owner
   * can correct the address instead of retyping it.
   */
  function commitBase(): Promise<void> {
    const src = source;
    const value = baseValue.trim();
    const current = (state?.base_url ?? "").trim();
    if (!state || !value || value === current) {
      if (!state) return Promise.resolve();
      committingValue.current = null;
      setBaseDraft(null);
      return Promise.resolve();
    }
    if (committingValue.current === value) return commitChain.current;
    committingValue.current = value;
    const run = commitChain.current.then(async () => {
      if (!alive.current) return;
      setTested(null);
      setTestConfirm(false);
      // The old probe answered for the old address: clear it so Running/Checking and the model list
      // belong to the address that was just saved.
      const previous = probeRef.current;
      const cleared = { ...probeRef.current };
      delete cleared[src];
      probeRef.current = cleared;
      setProbes(cleared);
      const ok = await save({ base_url: value }, { base_url: value });
      if (!alive.current) return;
      if (!ok) {
        // Nothing was saved, so the old address is still the truth: bring its probe back and leave the
        // typed draft in the field for the owner to fix.
        probeRef.current = previous;
        setProbes(previous);
        committingValue.current = null;
        return;
      }
      // The saved value is the new snapshot (#69a): your own save is never "changed elsewhere".
      tmDraft.adopt({ source: src, base_url: value });
      // A newer edit may have replaced the draft while this one was saving: only clear the one just saved.
      setBaseDraft((d) => (d && d.value.trim() === value ? null : d));
      if (src !== "cloud") void probe(src, true);
    });
    commitChain.current = run.catch(() => {});
    return commitChain.current;
  }

  async function runTest(confirmCloud = false) {
    if (!state || testing) return;
    setTesting(true);
    setTested(null);
    try {
      // Change 44: a Built-in test names its source and never asks for cloud consent.
      const r =
        state.source === "builtin"
          ? normaliseTest(await builtinTest(), state.source, state.model)
          : await api.testTextModel(confirmCloud);
      if (alive.current) setTested(r);
    } catch (e) {
      if (!alive.current) return;
      // A backend that wants consent for a cloud test says so; ask and let the owner retry.
      if (e instanceof ApiError && e.status === 409 && /confirm/i.test(e.message)) {
        setTestConfirm(true);
        return;
      }
      setTested({ ok: false, source: state.source, model: state.model, sec: 0, error: errText(e) });
    } finally {
      if (alive.current) setTesting(false);
    }
  }

  /**
   * #56n4: Save / Clear the LM Studio token. The PUT is the card's own serialised save (write-only field); the
   * backend drops its cached probe, so the dot, the list and the badge are asked again with the new token.
   */
  async function saveToken(value: string) {
    if (tokenSaving) return;
    setTokenSaving(true);
    setTokenErr("");
    // quiet: the refusal is the field's own line (S2), not the card's generic bar
    const ok = await save({ lmstudio_token: value }, undefined, true);
    if (!alive.current) return;
    setTokenSaving(false);
    if (ok) {
      setTokenDraft("");
      void probe("lmstudio", true);
    } else {
      setTokenErr(`Couldn't save the text model. ${lastSaveError.current ?? ""}`.trim());
    }
  }

  const pill = state ? pillFor(state, probes, tested) : null;
  const currentTest = tested && state && tested.source === state.source ? tested : null;
  const builtin = state?.builtin ?? null;
  const builtinModel = builtin ? primaryModel(builtin) : null;
  const builtinEligible = !!builtin && (builtin.band === "swap" || builtin.band === "room");
  const builtinInstalled = !!builtinModel?.installed;
  // A worker that cannot download (`download_supported: false`, the Mac) can never be downloading: never poll
  // it at 1 Hz for a progress stream that does not exist. #49: the stream belongs to **any** row — an added
  // custom model downloads without being the saved one, and its named progress line needs the poll too.
  const builtinDownloading =
    !!builtin && canDownload(builtin) && builtin.models.some((m) => downloadPhase(m) === "downloading");
  // The GPU is transcribing: a Built-in Test would queue behind it, so the card says so and disables it.
  const gpuBusy = !!health && (!!health.worker?.busy || (health.queue?.running ?? 0) > 0);
  const localRunning = probeNow?.running === true;
  const localModels = probeModels(probeNow);
  const cloudAvailable = !!state && sourceInfo(state, "cloud").available;
  const isLocal = source === "lmstudio" || source === "ollama";
  /**
   * #54: an LM Studio older than 0.4.0 has no `/api/v1/models`, so nothing can load or unload the model
   * through its API — clean-ups still run against whatever the owner loaded by hand. `supported === false` is
   * the only evidence of that; a probe that has not answered yet (or a backend that does not report it) is
   * never read as old.
   */
  const lmOldServer = source === "lmstudio" && localRunning && probeNow?.residency?.supported === false;
  /**
   * `supported === null` is "the backend did not say" (no probe answer yet, or no residency block): the card must
   * not promise a load/unload it has no evidence for. Only an explicit `true` earns the new footer line.
   */
  const lmResidency = source === "lmstudio" && probeNow?.residency?.supported === true;
  /**
   * GS-7 (#58e): GPU sharing shows where the #54 switch did — LM Studio running, 0.4.0 or newer (it can load and
   * unload), and the worker online (its memory is what Smart reads).
   */
  const workerOnline = !!health?.worker?.online && health?.status !== "worker_offline";
  const showUnloadTick = source === "lmstudio" && localRunning && !lmOldServer && workerOnline;
  /** A local server's list is the truth: another source's saved id is never shown as a "custom id". */
  const modelShown = state?.model
    ? isLocal && probeNow?.running && !probeNow.models.some((m) => m.id === state.model)
      ? ""
      : state.model
    : "";

  // A model the selected local server does not list (switched source, edited URL, deleted from the
  // server) is cleared once a **fresh** probe comes back with a real list, so the picker goes back to
  // "choose a model…". Review W2: an empty list is never evidence — a Base URL that answers at the root
  // but 404s on /v1/models (a typo) also reads running:true with no models, and clearing there would
  // silently delete the owner's choice. The "check the Base URL" note is the answer for that case.
  useEffect(() => {
    if (!state || !isLocal || !state.model || !probeNow?.running) return;
    // A cached probe already answered for an older state: only a refreshed one may clear anything.
    if (probeNow.cached) return;
    if (probeNow.models.length === 0) return;
    if (probeNow.models.some((m) => m.id === state.model)) return;
    const key = `${source}|${state.model}|${state.base_url ?? ""}|${probeNow.fetched_at}`;
    if (modelClears.current === key) return;
    modelClears.current = key;
    void save({ model: "" }, { model: "" });
    // `save` is re-created each render; only the values in the key may trigger this again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source, state?.model, state?.base_url, probeNow?.running, probeNow?.cached, probeNow?.models.length, probeNow?.fetched_at]);

  // Change 44: while a download runs, the card re-reads its state once a second (the worker streams progress
  // through `GET /api/textmodel`). Nothing else is polled, and opening the tab still makes one request.
  useEffect(() => {
    if (!builtinDownloading) return;
    const t = setTimeout(() => void refreshState(), 1000);
    return () => clearTimeout(t);
  }, [builtinDownloading, state, refreshState]);

  const canTest =
    !!state &&
    !busy &&
    !testing &&
    (source === "builtin"
      ? builtinEligible && builtinInstalled && !gpuBusy
      : source === "cloud"
        ? state.cloud_allowed && cloudAvailable && !!state.model
        : localRunning && !!modelShown);
  // Refresh is always a safe re-read (change 44: it is how a card whose worker reported no memory recovers).
  const canRefresh = !!state;

  const footMessage = (() => {
    if (!state) return null;
    if (currentTest) {
      if (currentTest.ok) return <span className="msg ok">✓ Works{currentTest.sec != null ? ` · ${secLabel(currentTest.sec)}` : ""}</span>;
      const raw = currentTest.error || (source === "cloud" ? "The provider did not answer." : "No answer from the model.");
      const friendly = lmStudioTempHint(raw);
      if (friendly)
        return (
          <>
            <span className="msg err" title={raw}>✗ {friendly}</span>
            <span className="sub tm-tech" title={raw}>{raw}</span>
          </>
        );
      return <span className="msg err">✗ {raw}</span>;
    }
    if (source === "cloud") {
      if (!state.cloud_allowed) return <span className="msg">Cloud clean-up is off.</span>;
      if (!cloudAvailable) return null;
      if (!state.model) return <span className="msg">No model to test yet.</span>;
      return null;
    }
    if (source === "builtin") {
      // Change 44: the footer keeps the result and the reason Test is off; the buttons live in the header.
      if (!builtinEligible) return null;
      if (gpuBusy) return <span className="msg">The GPU is transcribing right now — clean up when the job finishes.</span>;
      return null;
    }
    if (!localRunning) return <span className="msg">No text model found.</span>;
    if (!modelShown) return <span className="msg">No model to test yet.</span>;
    return null;
  })();

  const footnote = (() => {
    if (!state) return "";
    if (source === "cloud") {
      return cloudAvailable ? "Your provider key is used. Nothing is sent until you allow it here and confirm each clean-up." : "";
    }
    if (source === "builtin") {
      if (!builtinEligible) return "";
      return "Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.";
    }
    if (source === "lmstudio") {
      // #54: the app loads the model for the run and unloads it after, so the promise is about the API, not
      // about a model the owner keeps resident. It is only made when the server said `supported: true`; an
      // older LM Studio can only ever be unloaded by its owner, and an unanswered probe proves nothing.
      if (!localRunning) return "";
      if (lmOldServer) return "Only the transcript lines go to that machine.";
      if (lmResidency) return "Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the transcript lines go to that machine.";
      return "Clean up sends the transcript lines to this model. Nothing else leaves this machine.";
    }
    if (probeNow && !probeNow.running) return "";
    return "Clean up sends the transcript lines to this model. Nothing else leaves this machine.";
  })();

  /** #56n4: LM Studio answered 401/403 on the last probe — the token field goes red with its sentence. */
  const tokenBad = source === "lmstudio" && !!probeNow?.auth;
  /** A65: the token being typed is judged at once (no spaces / address) and asked of LM Studio 800 ms after (local, free). */
  const tokenCheck = useKeyCheck({ kind: "token", value: tokenDraft, enabled: source === "lmstudio", run: lmTokenRunner(tokenDraft) });

  const pillClass = pill ? (pill.tone === "ok" ? "ok" : pill.tone === "warn" ? "warn" : pill.tone === "bad" ? "bad" : "neutral") : "";
  // #71-9: the tile says what the header pill says (neutral = off), and which source is selected.
  useTileReport(
    "text-model",
    status === "loading"
      ? { loading: true }
      : status === "error" || !state
        ? { tone: "bad", word: "Couldn't load" }
        : { tone: !pill || pill.tone === "neutral" ? "off" : pill.tone, word: pill?.text ?? "Not set up", value: sourceInfo(state, source).label },
  );

  const cloudRow = cloudProvider(providers, state?.provider_id);
  const cloudSub = cloudRow
    ? cloudRow.last_test?.ok
      ? `key saved · tested ${relTime(cloudRow.last_test.at)}`
      : "key saved · not tested yet"
    : "a saved key is needed";
  const cloudChoices = (providers ?? []).filter((p) => p.enabled && p.has_key && !!p.model);

  // The cloud list is unknown until its picker is opened; `null` keeps ModelCombo from calling a saved
  // id a "custom id" before that.
  const modelData: ComboData | null =
    source === "cloud" ? (probes.cloud ? { models: probeModels(probes.cloud) } : null) : { models: localModels };

  // Translate with (13 Dec): its own source reuses the card's probes; the cloud list is still only fetched on open.
  const trEngine = state?.translate_engine ?? "text";
  const trSource = state?.translate_source ?? "same";
  const cloudOk = !!state?.cloud_allowed && cloudAvailable;
  const trData: ComboData | null =
    trSource === "same" ? null : trSource === "cloud" && !probes.cloud ? null : { models: probeModels(probes[trSource]) };

  return (
    <section className="card tmodel" id="tmcard" aria-labelledby="h-tmodel">
      <div className="ch">
        <h2 id="h-tmodel">Text model</h2>
        <span className="note left">clean-up · translation · edit by voice · assistant · summaries · speaker names</span>
        <span className="end">
          {pill && (
            <span className={`pill ${pillClass}`}>
              {pill.tone === "ok" && <Dot state="ok" />}
              {pill.text}
            </span>
          )}
          {/* Change 44 (owner answer 7): Test / Refresh at the card header's top-right, never flush with the
              bottom edge. Built-in only — the other sources keep #37's footer row. */}
          {source === "builtin" && state && (
            <>
              {builtinEligible && (
                <button type="button" className="btn sm" disabled={!canTest} onClick={() => void runTest()}>
                  {testing ? "Testing…" : "Test"}
                </button>
              )}
              <button type="button" className="btn sm ghost" disabled={busy} onClick={refreshNow}>
                Refresh
              </button>
            </>
          )}
        </span>
      </div>

      {/* #71-11: the one skeleton / error strip pattern. */}
      {status === "loading" && <SkeletonRows rows={4} label="Loading the text model…" />}

      {status === "error" && <SysError onRetry={() => setReload((n) => n + 1)}>Couldn&apos;t load the text model.</SysError>}

      {status === "ready" && state && (
        <>
          <div className="tmseg">
            <div className="seg" role="group" aria-label="Text model source">
              {SOURCE_IDS.map((id) => {
                const d = sourceDot(state, probes, id);
                return (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={source === id}
                    aria-label={`${sourceInfo(state, id).label}, ${DOT_WORD[d]}`}
                    onClick={() => void pickSource(id)}
                  >
                    {sourceInfo(state, id).label}
                    <Dot state={d} />
                  </button>
                );
              })}
            </div>
          </div>

          {/* LM Studio / Ollama */}
          {(source === "lmstudio" || source === "ollama") && (
            <>
              <ChangedElsewhere
                show={baseClash} changed={tmDraft.changed} overlap={tmDraft.overlap} onReload={reloadBase} what="the Base URL" />
              {baseReloaded && !baseDraft && <span className="smsg ok tmrel" role="status">{RELOADED_TEXT}</span>}
              <dl className="kv tm">
                <dt><label htmlFor="tm-base">Base URL</label></dt>
                <dd>
                  <span className="field">
                    <input
                      id="tm-base"
                      value={baseValue}
                      aria-label="Base URL"
                      aria-describedby="tm-base-hint"
                      aria-invalid={!!saveErr?.patch.base_url || undefined}
                      title={baseValue}
                      spellCheck={false}
                      onChange={(e) => {
                        setBaseDraft({ source, value: e.target.value });
                        setBaseReloaded(false);
                      }}
                      onBlur={() => {
                        if (!baseClash) void commitBase();
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          if (baseClash) void commitBase();
                          e.currentTarget.blur();
                        } else if (e.key === "Escape") {
                          setBaseDraft(null);
                        }
                      }}
                    />
                  </span>
                  <StatusLine on={localRunning} checking={!probeNow && !!probing[source]} />
                  <span id="tm-base-hint" className="sub tmsub">
                    Use the LAN address if the model runs on another machine (e.g. http://192.168.1.50:1234/v1).
                  </span>
                </dd>
                {/* #56n4: one optional token, LM Studio only (Ollama has no authentication). Write-only: a saved
                    token shows a fixed mask, never its value. */}
                {source === "lmstudio" && (
                  <>
                    <dt className="p56t-dt"><label htmlFor="tm-token">LM Studio token</label></dt>
                    <dd className="p56t-dd">
                      <span className={`field${tokenBad || tokenErr ? " bad" : ""}`}>
                        <input
                          id="tm-token"
                          type="password"
                          autoComplete="new-password"
                          spellCheck={false}
                          value={tokenDraft}
                          placeholder={state.lmstudio_token_set ? "••••••••••••" : "Not set"}
                          aria-describedby={[
                            tokenErr ? "tm-token-save-err" : "",
                            tokenBad ? "tm-token-err" : "",
                            tokenDraft ? "tm-token-live" : "",
                            state.lmstudio_token_set ? "tm-token-saved" : "",
                            "tm-token-hint",
                          ].filter(Boolean).join(" ")}
                          aria-invalid={tokenBad || !!tokenErr || undefined}
                          onChange={(e) => {
                            setTokenDraft(e.target.value);
                            setTokenErr("");
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && tokenDraft.trim() && tokenCheck.fmt.state !== "bad") {
                              e.preventDefault();
                              void saveToken(tokenDraft);
                            } else if (e.key === "Escape") {
                              setTokenDraft("");
                            }
                          }}
                        />
                      </span>
                      <span className="p56t-b">
                        <button
                          type="button"
                          className="btn sm"
                          disabled={!tokenDraft.trim() || tokenSaving || busy || tokenCheck.fmt.state === "bad"}
                          onClick={() => void saveToken(tokenDraft)}
                        >
                          {tokenSaving && tokenDraft ? "Saving…" : "Save"}
                        </button>
                        {state.lmstudio_token_set && (
                          <button
                            type="button"
                            className="btn sm ghost"
                            disabled={tokenSaving || busy}
                            onClick={() => void saveToken("")}
                          >
                            Clear
                          </button>
                        )}
                      </span>
                      <KeyStatus id="tm-token-live" fmt={tokenCheck.fmt} live={tokenCheck.live} />
                      {tokenErr && (
                        <span className="p56t-err" id="tm-token-save-err" role="alert">
                          <Icon name="alert" />
                          {tokenErr}
                        </span>
                      )}
                      {state.lmstudio_token_set && (state.lmstudio_token_applies === false ? (
                        // W3: a token is only ever sent to the host it was saved for
                        <span id="tm-token-saved" className="sub tmsub p56t-other">
                          A token is saved for {state.lmstudio_token_host ?? "another address"} — it isn&apos;t sent to this
                          Base URL. Save it again to use it here.
                        </span>
                      ) : (
                        <span id="tm-token-saved" className="sr">A token is saved.</span>
                      ))}
                      {tokenBad && (
                        <span className="p56t-err" id="tm-token-err" role="alert">
                          <Icon name="alert" />
                          {probeNow?.auth === "refused"
                            ? "LM Studio refused the token — check it in LM Studio → Developer → Server Settings."
                            : "LM Studio requires a token — paste it here. It is in LM Studio → Developer → Server Settings."}
                        </span>
                      )}
                      <span id="tm-token-hint" className="sub tmsub">Optional · only needed if LM Studio requires authentication.</span>
                    </dd>
                  </>
                )}
                <dt>Model</dt>
                <dd>
                  {localRunning && (localModels.length > 0 || modelShown) ? (
                    <ModelCombo
                      label={source === "ollama" ? "Ollama" : "LM Studio"}
                      value={modelShown}
                      data={modelData}
                      loading={!!probing[source]}
                      error={probeErr[source] ? probeErrorText(probeErr[source]) : null}
                      onRefresh={() => void probe(source, true)}
                      onCommit={(id) => void save({ model: id }, { model: id })}
                      footer={modelData ? `${modelData.models.length} ${modelData.models.length === 1 ? "model" : "models"} · read from ${source === "ollama" ? "Ollama" : "LM Studio"}` : undefined}
                      onOpen={() => void probe(source)}
                    />
                  ) : (
                    <button type="button" className="pkf" disabled aria-label="Model">
                      <span className="pid ph">{localRunning ? "No model loaded" : "—"}</span>
                    </button>
                  )}
                  {modelShown && localRunning && (
                    <span className="sub">{modelMeta(localModels.find((m) => m.id === modelShown), probes[source]?.models.find((m) => m.id === modelShown)?.loaded ? modelShown : null)}</span>
                  )}
                </dd>
              </dl>
              {lmOldServer && (
                <Note title="LM Studio 0.4.0 or later is needed">
                  This LM Studio is older than 0.4.0, so the app can&apos;t load or unload the model through its
                  API — clean-ups still work as before. Update LM Studio, or keep the model loaded yourself.
                </Note>
              )}
              {localRunning && localModels.length === 0 && !tokenBad && (
                <div className="tmnote">
                  <Icon name="alert" />
                  <div>
                    No models found at <code>{state.base_url ?? probeNow?.base_url ?? ""}</code> — check the Base URL and press Refresh.
                  </div>
                </div>
              )}
              {/* #71-11: nothing running — the one empty pattern, with the way out (the Built-in source). */}
              {probes.lmstudio && probes.ollama && !probes.lmstudio.running && !probes.ollama.running && (
                <SysEmpty
                  title="No text model running"
                  action={sourceDot(state, probes, "builtin") !== "na" ? <button type="button" className="btn sm" onClick={() => void pickSource("builtin")}>Use built-in</button> : undefined}
                >
                  Start LM Studio or Ollama, or use the built-in model.
                </SysEmpty>
              )}
              {probeErr[source] && (
                <div className="fbar" role="alert">
                  <span className="msg err">✗ {probeErrorText(probeErr[source])}</span>
                  <span className="cbtns">
                    <button type="button" className="btn sm" onClick={() => void probe(source, true)}>Retry</button>
                  </span>
                </div>
              )}
              {/* GS-7 (#58e): GPU sharing replaces the #54 "Unload Whisper while cleaning up" switch in the same slot
                  and under the same conditions (LM Studio running, 0.4.0+, worker online). The Built-in panel keeps
                  its own band copy; Ollama and Cloud show nothing (there is no load/unload to drive). */}
              {showUnloadTick && <GpuSharing />}
            </>
          )}

          {/* Built-in: this card's own memory decides (change 44, 44a–f) */}
          {source === "builtin" && (
            <BuiltinPanel
              builtin={state.builtin}
              // W3: `source` is what the backend answered with (the saved source) — a pick is shown while its
              // save is in flight and rolled back if it fails — so the migration sentence can never describe a
              // clean-up that would actually run on another source.
              savedSourceIsBuiltin={source === "builtin"}
              testError={currentTest && !currentTest.ok ? currentTest.error : null}
              busy={busy}
              gpuBusy={gpuBusy}
              onPatch={saveBuiltin}
              onSaveCtx={saveCtx}
              onAction={runBuiltinAction}
              onPickSource={(id) => void pickSource(id)}
            />
          )}

          {/* Cloud: opt-in, and asked again on every clean-up (D3) */}
          {source === "cloud" && (
            <>
              {!cloudAvailable ? (
                <Note
                  title="No cloud provider"
                  links={<a className="link" href="#/system?tab=docs">Open Cloud AI</a>}
                >
                  {sourceInfo(state, "cloud").reason ?? "No cloud provider with an API key is saved (System → Cloud AI)."}
                </Note>
              ) : (
                <>
                  <div className="tmwarn">
                    <b><Icon name="alert" />The transcript text leaves this machine</b>
                    <p>Lines are sent to the provider below. Audio stays here, and the original transcript is kept.</p>
                    <div className="tmallow">
                      <label className="sw2">
                        <input
                          type="checkbox"
                          checked={state.cloud_allowed}
                          aria-label="Allow cloud clean-up"
                          onChange={(e) => void save({ cloud_allowed: e.target.checked }, { cloud_allowed: e.target.checked })}
                        />
                        <i aria-hidden="true" />
                      </label>
                      <span className="lab">Allow cloud clean-up</span>
                      <span className="sub">You&#39;ll be asked before every clean-up.</span>
                    </div>
                  </div>
                  <dl className="kv tm">
                    <dt><label htmlFor="tm-cloud-provider">Provider</label></dt>
                    <dd>
                      <select
                        id="tm-cloud-provider"
                        className="sel"
                        value={cloudChoices.some((p) => p.id === state.provider_id) ? state.provider_id ?? "" : ""}
                        disabled={!state.cloud_allowed}
                        onChange={(e) => void save({ provider_id: e.target.value }, { provider_id: e.target.value || null })}
                      >
                        <option value="">First saved provider</option>
                        {cloudChoices.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                      </select>
                      <span className="sub">{cloudSub}</span>
                    </dd>
                    <dt>Model</dt>
                    <dd>
                      <ModelCombo
                        label="Cloud"
                        value={state.model}
                        data={modelData}
                        loading={!!probing.cloud}
                        error={probeErr.cloud ? probeErrorText(probeErr.cloud) : null}
                        onRefresh={() => void probe("cloud", true)}
                        onCommit={(id) => void save({ model: id }, { model: id })}
                        disabled={!state.cloud_allowed}
                        lockedText={state.cloud_allowed ? undefined : "Cloud clean-up is off"}
                        footer={modelData ? `${modelData.models.length} ${modelData.models.length === 1 ? "model" : "models"}` : undefined}
                        onOpen={() => void probe("cloud")}
                      />
                      {state.cloud_allowed && state.model && contextLabel(probeModels(probes.cloud).find((m) => m.id === state.model)?.context_tokens) && (
                        <span className="sub">{contextLabel(probeModels(probes.cloud).find((m) => m.id === state.model)?.context_tokens)}</span>
                      )}
                    </dd>
                  </dl>
                </>
              )}
            </>
          )}

          {/* 13 Dec: what Translate runs on — Whisper translates the speech, the text model translates the transcript. */}
          <dl className="kv tm">
            <dt><label htmlFor="tm-tr-engine">Translate with</label></dt>
            <dd>
              <select
                id="tm-tr-engine"
                className="sel"
                value={trEngine}
                aria-describedby={largeInstalled ? undefined : "tm-tr-missing"}
                onChange={(e) => {
                  const v = e.target.value as "text" | "whisper";
                  void save({ translate_engine: v }, { translate_engine: v });
                }}
              >
                <option value="text">Text model — transcribe, then translate the text</option>
                <option value="whisper" disabled={!largeInstalled}>Whisper Large-v3 — speech translate</option>
              </select>
              {!largeInstalled && (
                <span id="tm-tr-missing" className={trEngine === "whisper" ? "msg err" : "sub"}>
                  {trEngine === "whisper" ? "✗ Whisper Large-v3 is not installed — " : "Whisper Large-v3: not installed — "}
                  download it in <a className="link" href="#/system?tab=models">System → Models</a>.
                </span>
              )}
            </dd>
            {trEngine === "text" && (
              <>
                <dt><label htmlFor="tm-tr-source">Text model for translation</label></dt>
                <dd>
                  <select
                    id="tm-tr-source"
                    className="sel"
                    value={trSource}
                    onChange={(e) => {
                      const v = e.target.value as typeof trSource;
                      // A model id belongs to its source: a new source starts unchosen.
                      void save({ translate_source: v, translate_model: "" }, { translate_source: v, translate_model: "" });
                    }}
                  >
                    <option value="same">Same as Text model</option>
                    <option value="lmstudio">{sourceInfo(state, "lmstudio").label}</option>
                    <option value="ollama">{sourceInfo(state, "ollama").label}</option>
                    {(cloudOk || trSource === "cloud") && <option value="cloud">{sourceInfo(state, "cloud").label}</option>}
                  </select>
                  {trSource !== "same" && (
                    <ModelCombo
                      label="Translation"
                      value={state.translate_model ?? ""}
                      data={trData}
                      loading={!!probing[trSource]}
                      error={probeErr[trSource] ? probeErrorText(probeErr[trSource]) : null}
                      onRefresh={() => void probe(trSource, true)}
                      onCommit={(id) => void save({ translate_model: id }, { translate_model: id })}
                      disabled={trSource === "cloud" && !cloudOk}
                      lockedText={trSource === "cloud" && !cloudOk ? "Cloud clean-up is off" : undefined}
                      onOpen={() => void probe(trSource)}
                    />
                  )}
                </dd>
              </>
            )}
          </dl>

          {/* A64: how much the model thinks, per task. Auto = today's request, unchanged. */}
          <div className="tmthink" role="group" aria-labelledby="tm-think-h">
            <h3 id="tm-think-h" className="subh">Thinking</h3>
            {state.thinking_support === "no" ? (
              <p className="sub tmsub" id="tm-think-note">
                {state.source === "builtin"
                  ? "The built-in model doesn't think, so these levels have no effect on it."
                  : "This model doesn't take a thinking level (the server refused it), so these levels are ignored."}
              </p>
            ) : (
              <p className="sub tmsub" id="tm-think-note">
                {state.thinking_support === "unknown"
                  ? "Auto leaves the request as it is. A level is sent to models that support it; if this one doesn't, the app tries once and stops asking."
                  : "Auto leaves the request as it is. Higher levels think longer: slower, and more output tokens on a cloud model."}
                {" "}High gives a local model twice the token room.
              </p>
            )}
            <dl className="kv tmthinkl">
              {THINKING_TASKS.map((t) => (
                <Fragment key={t.id}>
                  <dt><label htmlFor={`tm-think-${t.id}`}>{t.label}</label></dt>
                  <dd>
                    <select
                      id={`tm-think-${t.id}`}
                      className="sel"
                      value={state.thinking?.[t.id] ?? "auto"}
                      disabled={state.thinking_support === "no" && state.source === "builtin"}
                      aria-describedby="tm-think-note"
                      onChange={(e) => {
                        const level = e.target.value as ThinkingLevel;
                        void save({ thinking: { [t.id]: level } }, { thinking: { ...(state.thinking as Record<ThinkingTask, ThinkingLevel>), [t.id]: level } });
                      }}
                    >
                      {THINKING_LEVELS.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
                    </select>
                    <span className="sub">{t.hint}</span>
                  </dd>
                </Fragment>
              ))}
            </dl>
          </div>

          {testConfirm && state && (
            <div className="confirm" role="alertdialog" aria-labelledby="tm-test-confirm">
              <p id="tm-test-confirm">
                Send a test line to {cloudLabel(providers, state.provider_id, state.model)}? The text leaves this machine.
              </p>
              <div className="cbtns">
                <button type="button" className="btn sm" autoFocus onClick={() => setTestConfirm(false)}>Cancel</button>
                <button
                  type="button"
                  className="btn sm primary"
                  onClick={() => {
                    setTestConfirm(false);
                    void runTest(true);
                  }}
                >
                  Test anyway
                </button>
              </div>
            </div>
          )}

          {/* Change 44: Built-in's Test/Refresh are in the header; the footer keeps the result and the reason. */}
          {source === "builtin"
            ? footMessage && <div className="fbar">{footMessage}</div>
            : (footMessage || canTest || canRefresh) && (
                <div className="fbar">
                  {footMessage}
                  <span className="cbtns">
                    {canTest && (
                      <button
                        type="button"
                        className="btn sm"
                        disabled={testing}
                        onClick={() => (source === "cloud" ? setTestConfirm(true) : void runTest())}
                      >
                        {testing ? "Testing…" : "Test"}
                      </button>
                    )}
                    {canRefresh && (
                      <button
                        type="button"
                        className="btn sm ghost"
                        disabled={busy || !!probing[source]}
                        onClick={refreshNow}
                      >
                        Refresh
                      </button>
                    )}
                  </span>
                </div>
              )}

          {saveErr && (
            <div className="fbar" role="alert">
              <span className="msg err">{saveErr.text}</span>
              <span className="cbtns">
                <button type="button" className="btn sm" disabled={busy} onClick={() => void save(saveErr.patch)}>Retry</button>
              </span>
            </div>
          )}

          {footnote && <div className="hint top">{footnote}</div>}
        </>
      )}
      {/* #71-9: the old Clean up card, as one line (Clean up runs on a finished transcript, not from here). */}
      <div className="sysline">Clean up a finished recording from its <b>Clean up</b> tab · the original is kept.</div>
    </section>
  );
}

// ---------------------------------------------------------------------------------------- Built-in panel

/**
 * What saving a typed context answered (#47g). A worker 507 keeps the old context and needs the two ways
 * out; the app's own 422 is a field error inside the panel. Both carry the numbers the sentence quotes.
 */
interface CtxSaveResult {
  ok: boolean;
  status: number | null;
  message: string | null;
  body: Record<string, unknown> | null;
}

interface BuiltinPanelProps {
  builtin: BuiltinState | null;
  /**
   * Stage A/W3: the app's **saved** clean-up source is Built-in. The migration sentence is a claim about that
   * saved model, so it is only ever true here — with LM Studio, Ollama or the cloud saved, clean-ups run fine
   * whatever a built-in row is downloading.
   */
  savedSourceIsBuiltin: boolean;
  /** The last Test's sentence when it failed: a worker 507 is the card's red block, not only the footer ✗. */
  testError: string | null;
  busy: boolean;
  /** The GPU is transcribing: a Remove/Download would 409 or queue, so the card greys those actions. */
  gpuBusy: boolean;
  onPatch: (patch: BuiltinPatch, optimistic?: Partial<BuiltinState>) => Promise<string | null>;
  onSaveCtx: (nCtx: number) => Promise<CtxSaveResult>;
  onAction: (run: () => Promise<unknown>) => Promise<string | null>;
  onPickSource: (id: TextModelSource) => void;
}

function SourceLinks({ onPick }: { onPick: (id: TextModelSource) => void }) {
  return (
    <>
      <button type="button" className="link" onClick={() => onPick("lmstudio")}>Use LM Studio</button>
      <button type="button" className="link" onClick={() => onPick("ollama")}>Use Ollama</button>
    </>
  );
}

/** What an open "unload Whisper" confirm is asking about: the values that make its sentence true. */
const confirmSubject = (b: BuiltinState) => `${b.band}|${b.model}|${b.unloadWhisper}`;

/**
 * How long `Added — … is ready to use.` stays after the row is installed (or after a payload stops listing it).
 * It is an acknowledgement of one action, not a permanent state of the card.
 */
const ADDED_MS = 10_000;

/**
 * Change 44 (approved 44a–f): the Built-in source panel of the **Text model** card.
 *
 * The worker decides the band and every number; this panel only renders them. One action at a time sits at
 * the right of the Model row (Download → Cancel → Retry download, or Loaded / Not loaded), the swap switch
 * is a real checkbox that asks before it is turned off, and the Context options carry the worker's measured
 * KV cost. Nothing here costs anything until Download or the header's Test is pressed.
 */
function BuiltinPanel({ builtin, savedSourceIsBuiltin, testError, busy, gpuBusy, onPatch, onSaveCtx, onAction, onPickSource }: BuiltinPanelProps) {
  const [confirmOff, setConfirmOff] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [acting, setActing] = useState<"download" | "cancel" | "unload" | "remove" | "removelist" | null>(null);
  /** 26 Oct 2026: Remove from disk asks first (the files are gone); Unload does not (it is reversible). */
  const [confirmRemove, setConfirmRemove] = useState(false);
  /** What the last Unload / Remove did, said in one line next to the row. */
  const [result, setResult] = useState<string | null>(null);
  /** #49: the four-step `Add model…` dialog, and the row the last accepted add created (never selected). */
  const [addOpen, setAddOpen] = useState(false);
  const [added, setAdded] = useState<{ key: string; label: string } | null>(null);
  const addBtn = useRef<HTMLButtonElement | null>(null);
  /** The `confirmSubject` the question was asked against; null when nothing is open. */
  const confirmAsked = useRef<string | null>(null);
  const confirmNow = builtin ? confirmSubject(builtin) : null;
  /** 47g: the `Custom…` panel — closed, open (its own number field), with the applied value untouched. */
  const [ctxOpen, setCtxOpen] = useState(false);
  /** The number in `K`, exactly as typed: never clamped, never rounded here (the app snaps on save). */
  const [ctxDraft, setCtxDraft] = useState("");
  /** The app's own 422 (a value outside the range): a field error inside the panel, not the red block. */
  const [ctxFieldError, setCtxFieldError] = useState<string | null>(null);
  /** A worker 507: the saved context did not move, and the two ways out are offered beside the row. */
  const [ctxRefused, setCtxRefused] = useState<{ text: string; previous: number | null } | null>(null);
  const [ctxSaving, setCtxSaving] = useState(false);
  const ctxSelectRef = useRef<HTMLSelectElement | null>(null);

  /**
   * A Refresh, a download poll, a save's answer or another tab can replace `builtin` under an open confirm:
   * close it only when what it asks about actually moved, never merely because a new answer arrived. Closing
   * on every new state object reverted the owner's click itself — the question appeared and vanished (or
   * never appeared) when a poll landed right after it, so a late flush of this effect could undo the tick.
   */
  useEffect(() => {
    if (!confirmOff) return;
    if (confirmNow !== null && confirmNow === confirmAsked.current) return;
    confirmAsked.current = null;
    setConfirmOff(false);
  }, [confirmOff, confirmNow]);

  function askOff() {
    confirmAsked.current = confirmNow;
    setConfirmOff(true);
  }

  function closeConfirm() {
    confirmAsked.current = null;
    setConfirmOff(false);
  }

  /**
   * W4: `Added — …` is cleared on a short window, never the instant a payload disagrees with it. The window
   * waits while the added row is downloading (the named progress line is the signal then) and starts once the
   * row is installed or no longer listed — a stale answer must not erase the only positive confirmation, and a
   * later `GET` that lists the row again simply shows the card's normal row.
   */
  useEffect(() => {
    if (!added) return;
    const row = builtin?.models.find((m) => m.key === added.key) ?? null;
    if (row && !row.installed) return;
    const t = setTimeout(() => setAdded(null), ADDED_MS);
    return () => clearTimeout(t);
  }, [added, builtin]);

  if (!builtin) {
    return (
      <Note title="Not available here" links={<SourceLinks onPick={onPickSource} />}>
        This GPU worker does not report its memory, so the clean-up model can&apos;t be sized.
      </Note>
    );
  }

  const eligible = builtin.band === "swap" || builtin.band === "room";
  const room = builtin.band === "room";
  const gpu = gpuLabel(builtin);
  const verdict = verdictLine(builtin);
  /**
   * 47a: the row the **saved** choice names, strictly. When the payload lists no such key the select keeps the
   * owner's choice and the row-level lines are omitted — `primaryModel` is never shown as if it were saved.
   */
  const model = savedRow(builtin);
  const savedKey = builtin.model || model?.key || "";
  const phase = model ? downloadPhase(model) : "idle";
  const pct = model ? downloadPercent(model.download) : null;
  /**
   * The native Mac worker has no `/text/download`: the app says so in `builtin.download_supported`. When it
   * is `false` the card never offers Download/Retry (it could only 404) and says why in one line instead.
   */
  const downloadable = canDownload(builtin);
  const downloadNote = downloadable ? null : downloadUnavailableNote(builtin);
  /**
   * 27 Oct 2026: the row's word comes from `installed` + `loaded` (see `modelStatusWord`), not from
   * `builtin.loaded` alone — a model that was never downloaded cannot be "Not loaded", and a downloaded one
   * that the runtime does not hold says so.
   *
   * Review W2: the action follows the same per-row truth. Unload only when **this** model is the resident one;
   * otherwise Remove from disk is safe even while another built-in is loaded, because the worker's 409 is
   * `TEXT_RUNTIME.stats()["model"] == model_id` (worker/cuda/server.py → DELETE /text/model).
   */
  const statusWord = model ? modelStatusWord(model, builtin.loaded) : "";
  const modelResident = !!model && isResident(model, builtin.loaded);
  /** 47c: one line per cause (never one per row), and the chip describes the **selected** row only (47b). */
  const reasons = reasonLines(builtin);
  const chip = model ? chipFor(model) : null;
  const distill = model ? distillNote(model) : null;
  /** 47i: a listed row that is not what this card recommends keeps its place and says what it costs. */
  const costLine = model ? residentCostLine(model, builtin) : null;
  const migrated = model ? migrationLine(builtin, model, savedSourceIsBuiltin) : null;
  /** #47 follow-up: the saved key is no longer offered by this worker (the select keeps it selected). */
  const missing = modelMissingLine(builtin);
  const unverified = !!model && (model.allowed === false || model.unverifiedOnCard);
  /**
   * #49: the worker's custom-model budget decides whether `Add model…` exists at all, and a custom row's facts
   * are its own line (disk · estimated peak · runtime · licence) — a registry row keeps `modelFacts`.
   */
  const custom = builtin.custom;
  const customOn = custom?.supported === true;
  const budget = customBudget(custom);
  const addCard: AddCard = { totalMb: builtin.totalMb, memWord: memWord(builtin.memKind), line: verdict };
  const facts = model ? (model.custom ? customFacts(model, runtimeWord(builtin.runtime)) : modelFacts(model, builtin)) : "";
  /** The built-in rows keep the select's own list; #49 adds one `Custom` group after them. */
  const registryRows = builtin.models.filter((m) => !m.custom);
  const customRows = customGroup(builtin.models);
  /** The row the last add created, once the worker's answer listed it (49/Q3: never the saved one). */
  const addedNow = added ? (builtin.models.find((m) => m.key === added.key) ?? null) : null;
  const addedPct = addedNow ? downloadPercent(addedNow.download) : null;
  /** The added row's own phase — it is usually **not** the saved row, so its state is read here, not from `model`. */
  const addedPhase = addedNow ? downloadPhase(addedNow) : "idle";
  const addedDownloading = !!addedNow && addedNow.key !== savedKey && addedPhase === "downloading";
  /**
   * W1: the added row is not the saved one, so the row-level failure/cancel lines (which read `model`) never
   * apply to it. Without this branch a failed or cancelled download of a freshly added model was silent.
   */
  const addedFailed =
    !!addedNow && addedNow.key !== savedKey && (addedPhase === "failed" || addedPhase === "cancelled");
  /**
   * W4: the green `Added — … is ready to use.` is an acknowledgement, not a fact about the current payload.
   * It stays on the `added` flag (with the label it was given) while the row is still downloading, and for a
   * short window once it is installed **or** the payload stops listing it (`added.label` is what survives a
   * stale answer).
   */
  const addedReady = !!added && (!addedNow || addedNow.installed);
  const addedName = addedNow?.label ?? added?.label ?? "";
  const choices = contextChoices(builtin);
  const ctxNow = activeContext(builtin);
  /**
   * W2: while the saved choice is pending, the select shows what the worker **runs** (the honest value the
   * owner sees), and picking the saved option again re-sends it — that is how a refused push is retried.
   */
  const ctxRunning = runningContext(builtin);
  const ctxShown =
    builtin.contextPending && ctxRunning != null && choices.some((o) => o.nCtx === ctxRunning) ? ctxRunning : ctxNow;
  /** W2: the saved context the worker has not applied is said in words, never shown as if it were running. */
  const ctxNote = contextNote(builtin);
  /**
   * 47g: a context the presets do not carry (a typed one the worker accepted) is its own option — the
   * applied value is never hidden behind `Custom…`.
   */
  const ctxCustom = ctxShown != null && !choices.some((o) => o.nCtx === ctxShown) ? ctxShown : null;
  const ctxLimits = ctxRange(builtin);
  const ctxPanelOpen = ctxOpen;
  const ctxTyped = ctxDraft.trim() === "" ? NaN : Number(ctxDraft) * 1024;
  const ctxValid = ctxInRange(builtin, ctxTyped);
  /**
   * Review W5: the verdict is a **free-VRAM-with-unload** one (the worker's 507 basis), never the card's
   * total — and with no readable free figure the card gives no verdict and never disables on a guess.
   */
  const ctxEst = model && ctxValid ? ctxFit(model, builtin, ctxTyped) : null;
  const ctxOverCard = !!ctxEst?.over;
  /**
   * 47g + review: `Apply` also waits for an idle GPU — the worker reloads the model on that save, which a
   * running transcription would turn into the same 409 the row's Remove already greys for.
   */
  const ctxCanApply = ctxValid && !ctxOverCard && !ctxSaving && !busy && !gpuBusy;
  /** S1: a Python traceback becomes the owner's sentence, with the raw text kept as the tooltip. */
  const runtimeAlert = runtimeErrorText(builtin.runtime?.error);
  const effectiveOn = builtin.unloadWhisper ?? builtin.unloadDefault ?? !room;
  const tickOn = room ? false : effectiveOn && !confirmOff;
  const showWarn = !room && !effectiveOn;
  const vramShort = isVramShort(testError) || isVramShort(builtin.error);
  const plainError = vramShort ? null : builtin.error;

  async function apply(patch: BuiltinPatch, optimistic?: Partial<BuiltinState>) {
    setSaveError(null);
    const err = await onPatch(patch, optimistic);
    if (err) setSaveError(err);
  }

  function turnOn() {
    closeConfirm();
    void apply({ unload_whisper: true }, { unloadWhisper: true, risk: false });
  }

  /** Start (or retry) one row's download — the saved row or a custom row the add created (W1). */
  async function downloadRow(key: string) {
    setActionError(null);
    setActing("download");
    const err = await onAction(() => builtinDownload(key));
    setActionError(err);
    setActing(null);
  }

  async function download() {
    if (model) await downloadRow(model.key);
  }

  async function cancel() {
    setActionError(null);
    setActing("cancel");
    const err = await onAction(() => builtinCancelDownload());
    setActionError(err);
    setActing(null);
  }

  /** Release the GGUF and its VRAM; the files stay, so there is nothing to confirm. */
  async function unloadModel() {
    if (!model) return;
    setActionError(null);
    setResult(null);
    setActing("unload");
    const err = await onAction(() => api.textModelBuiltinUnload());
    if (err) setActionError(err);
    else {
      setResult(`Unloaded — ${model.label}.`);
      // The top bar's resident pill reads the same block: this must be visible there at once.
      // The top bar's resident pill reads the same block, and `/api/health` carries Whisper's half of the swap:
      // one residency beat updates the pill, the worker rows and this card's state at once.
      pollResidency();
    }
    setActing(null);
  }

  /** Delete the GGUF from the worker's disk (the saved choice and every setting stay). */
  async function removeModel() {
    if (!model) return;
    setConfirmRemove(false);
    setActionError(null);
    setResult(null);
    setActing("remove");
    const freed = freedLabel(model.diskMb, model.sizeBytes);
    const err = await onAction(() => api.textModelBuiltinDelete(model.key));
    if (err) setActionError(err);
    else {
      setResult(freed ? `Removed — ${freed} freed.` : "Removed.");
      // The header pill must stop claiming a model that is no longer on the card at all.
      pollResidency();
    }
    setActing(null);
  }

  /** Any Built-in download in flight blocks a delete (the worker would answer 409 downloading). */
  const anyDownloading = builtin.models.some((m) => downloadPhase(m) === "downloading");
  /** What the confirm promises to free — the worker's own `disk_mb` first, never a guess. */
  const frees = model ? freedLabel(model.diskMb, model.sizeBytes) : null;

  /**
   * #49 step 4's `Add model`. The worker answers with the card's state, so the same merge every other action
   * uses applies it; the new row is found by the repository and the file the dialog chose (the id is minted by
   * the worker). Nothing here writes `builtin_model` — 49/Q3: adding a model never selects it.
   */
  async function addModel(body: CustomAddInput): Promise<{
    error: string | null;
    row: { key: string; label: string } | null;
  }> {
    let answer: unknown = null;
    const err = await onAction(async () => {
      answer = await customAdd(body);
      return answer;
    });
    if (err) return { error: err, row: null };
    // A route may answer with the whole card state or with the `builtin` block alone; both carry the rows.
    const block = looksLikeTextState(answer)
      ? normaliseBuiltin(isRec(answer) ? answer.builtin : null)
      : builtinFromResponse(answer);
    const row = block ? addedRow(block.models, body.repo, body.file) : null;
    return { error: null, row: row ? { key: row.key, label: row.label } : null };
  }

  /**
   * 49e: `Remove from list` — the entry goes, nothing was on disk to lose. It is only offered when the row is
   * not installed, not in memory and not downloading, which is exactly what the worker would answer 409 for.
   * It takes the row explicitly, so the row an add created (never the saved one) can be removed too (W1).
   */
  async function removeFromList(key: string, label: string) {
    setActionError(null);
    setResult(null);
    setActing("removelist");
    const err = await onAction(() => customRemove(key));
    if (err) setActionError(err);
    else {
      setResult(`Removed — ${label}.`);
      setAdded((a) => (a && a.key === key ? null : a));
    }
    setActing(null);
  }

  const why = room
    ? "Not needed — this card holds both models."
    : whisperLine(builtin, effectiveOn ? "unload" : "keep");
  /** The red block's second line; empty when the worker reports no Whisper figure at all. */
  const holdsLine = vramShort ? whisperLine(builtin, "holds") : "";

  const slot = model ? (
    !downloadable ? (
      // No route on this worker: the row keeps its normal state word and the note below says why.
      <span className={`tmst${modelResident ? "" : " off"}`}>
        <Dot state={modelResident ? "ok" : "off"} />
        {statusWord}
      </span>
    ) : phase === "downloading" ? (
      <button type="button" className="btn sm" disabled={acting === "cancel" || gpuBusy} onClick={() => void cancel()}>
        {acting === "cancel" ? "Cancelling…" : "Cancel"}
      </button>
    ) : phase === "failed" ? (
      <button
        type="button"
        className="btn sm"
        disabled={acting === "download" || busy || gpuBusy}
        onClick={() => void download()}
      >
        Retry download
      </button>
    ) : !model.installed ? (
      <button
        type="button"
        className="btn sm"
        disabled={acting === "download" || busy || gpuBusy}
        onClick={() => void download()}
      >
        {acting === "download" ? "Starting…" : "Download"}
      </button>
    ) : (
      <>
        <span className={`tmst${modelResident ? "" : " off"}`}>
          <Dot state={modelResident ? "ok" : "off"} />
          {statusWord}
        </span>
        {modelResident && (
          // 26 Oct 2026: the resident clean-up model can be released without losing its files.
          <button type="button" className="btn sm" disabled={!!acting || busy} onClick={() => void unloadModel()}>
            {acting === "unload" ? "Unloading…" : "Unload"}
          </button>
        )}
      </>
    )
  ) : null;

  /**
   * 47f: the quiet destructive action at the right end of the row. It only exists while the model is on disk;
   * while it is in memory the slot above carries `Unload` and this one is greyed with the honest line; while
   * a download runs — or the GPU is transcribing — the worker would answer 409, so it waits.
   */
  /**
   * The file really is on the worker's disk: `installed` is the only field that says so.
   *
   * Review note 4 suggested keying this on `disk_mb > 0` instead. It cannot be: the worker publishes
   * `disk_mb` as **the model's size** whether or not it is installed (`worker/cuda/textmodels.py:766` —
   * `size_on_disk(id) if present else known.size_bytes`), so `disk_mb > 0` is true for every row. Gating on it
   * would make `Remove from list` unreachable (the Q6 dead end) and offer `Remove from disk` for a file that
   * is not there.
   */
  const onDisk = !!model && model.installed;
  const removeBlocked = !model || !onDisk || !downloadable
    ? null
    : modelResident
      ? "In memory — unload it to remove it."
      : anyDownloading || phase === "downloading"
        ? "Wait for the download to finish."
        : null;
  const removeAction =
    model && onDisk && downloadable ? (
      <button
        type="button"
        className="btn sm rmbtn"
        disabled={!!removeBlocked || !!acting || busy || gpuBusy}
        title={gpuBusy ? "The GPU is transcribing right now." : removeBlocked ?? undefined}
        onClick={() => setConfirmRemove(true)}
      >
        Remove from disk
      </button>
    ) : null;

  /**
   * 49e: `Remove from list` — the same quiet `.rmbtn`, next to `Remove from disk` and never at the same time:
   * it exists only while **nothing is on disk** (a downloaded file is freed by `Remove from disk`, which keeps
   * the entry). "Only while nothing is on disk" is also what makes it safe: the worker's 409 cases are the
   * three states this hides it in — on disk, in memory, downloading.
   */
  const listTarget =
    model?.custom && !onDisk && !modelResident && phase !== "downloading" && downloadable ? model : null;
  const listAction = listTarget ? (
    <button
      type="button"
      className="btn sm rmbtn"
      disabled={acting === "removelist" || busy || gpuBusy}
      title={gpuBusy ? "The GPU is transcribing right now." : undefined}
      onClick={() => void removeFromList(listTarget.key, listTarget.label)}
    >
      {acting === "removelist" ? "Removing…" : "Remove from list"}
    </button>
  ) : null;

  /** #49: a custom row carries its own `Custom` chip — a label, never a button (49/Q4). */
  const chipText = model?.custom ? "Custom" : (chip?.text ?? null);

  /** 47g: open the typed-context panel, prefilled with a value in `K` (the current context by default). */
  function openCtx(prefill?: number | null) {
    const nCtx = prefill ?? ctxShown ?? ctxNow ?? null;
    setCtxDraft(nCtx != null ? String(Math.round(nCtx / 1024)) : "");
    setCtxFieldError(null);
    setCtxRefused(null);
    setCtxOpen(true);
  }

  function closeCtx() {
    setCtxOpen(false);
    setCtxFieldError(null);
    // Focus goes back to the select that opened the panel (never lost in a closing row).
    requestAnimationFrame(() => ctxSelectRef.current?.focus());
  }

  /**
   * 47g: apply a typed context. The numbers are never corrected here — the app checks the range, the worker
   * has the last word. A 507 means the saved value did not move, so the row keeps the old context and the two
   * ways out are offered; the app's own 422 stays a field error inside the panel.
   */
  async function applyCtx() {
    if (!ctxCanApply || !builtin) return;
    setCtxSaving(true);
    setCtxFieldError(null);
    const previous = ctxShown ?? ctxNow ?? null;
    const r = await onSaveCtx(Math.round(ctxTyped));
    setCtxSaving(false);
    if (r.ok) {
      setCtxOpen(false);
      requestAnimationFrame(() => ctxSelectRef.current?.focus());
      return;
    }
    if (r.status === 507) {
      setCtxOpen(false);
      setCtxRefused({ text: ctxRefusalText(r.message, r.body, builtin), previous });
      return;
    }
    setCtxFieldError(r.message ?? "That context could not be saved.");
  }

  return (
    <>
      <dl className="kv tm">
        <dt>This card</dt>
        <dd>
          <span className="p44gpu" title={gpu}>{gpu}</span>
          <span className="sub tmsub">{verdict ?? "The GPU worker does not report its memory."}</span>
        </dd>

        {eligible && (
          <>
            <dt><label htmlFor="tm-bi-model">Model</label></dt>
            <dd>
              {savedKey && (
                <select
                  id="tm-bi-model"
                  className="sel"
                  value={savedKey}
                  disabled={busy}
                  onChange={(e) => {
                    const key = e.target.value;
                    if (key !== savedKey) void apply({ builtin_model: key }, { model: key });
                  }}
                >
                  {/* 47a: the worker's order, untouched — never sorted, filtered, hidden or disabled here.
                      A blocked row stays selectable (Q2 = A) and its reason is on the card (47c). #49: the
                      owner's own models follow in one `Custom` group, labelled by the file stem. */}
                  {registryRows.map((m) => (
                    <option key={m.key} value={m.key} title={m.disabledReason ?? undefined}>
                      {optionLabel(m)}
                    </option>
                  ))}
                  {customRows.length > 0 && (
                    <optgroup label="Custom">
                      {customRows.map((m) => (
                        <option key={m.key} value={m.key} title={m.disabledReason ?? m.blockedReason ?? undefined}>
                          {stemLabel(m.label)}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {/* 47a: the saved key the payload no longer lists keeps its place — never silently changed. */}
                  {savedKey && !builtin.models.some((m) => m.key === savedKey) && (
                    <option value={savedKey}>{savedKey}</option>
                  )}
                </select>
              )}
              {chipText && (
                <span className={`pill p47chip${model?.custom ? " cm-tag" : chip ? ` ${chip.tone}` : ""}`}>{chipText}</span>
              )}
              {slot}
              {removeAction}
              {listAction}
              {customOn ? (
                /* 49g: the quiet entry at the right end of the facts line, with the budget next to it. */
                <span className="sub tmsub cm-facts">
                  {facts && <span>{facts}</span>}
                  <span className="cm-right">
                    <button
                      ref={addBtn}
                      type="button"
                      className="cm-add"
                      aria-haspopup="dialog"
                      onClick={() => setAddOpen(true)}
                    >
                      Add model…
                    </button>
                    {budget && <span className="cm-use">· {budget.line}</span>}
                  </span>
                </span>
              ) : (
                facts && <span className="sub tmsub">{facts}</span>
              )}
              {custom?.warning && <span className="p47warn" role="status">{custom.warning}</span>}
              {costLine && <span className="sub tmsub p47cost">{costLine}</span>}
              {distill && <span className="sub tmsub p47dist">{distill}</span>}
              {migrated && <span className="sub tmsub p47keep">{migrated}</span>}
              {missing && <span className="p47warn" role="status">{missing}</span>}
              {model && downloadNote && !model.installed && (
                <span className="sub tmsub">{downloadNote}</span>
              )}
              {model && downloadable && phase === "downloading" && (
                <span className="p44prog">
                  {pct == null ? (
                    // Review S7: the worker did not say how big the file is. An indeterminate bar (no
                    // `aria-valuenow`) with the same 6 px geometry as the determinate one, so the row does
                    // not jump when the size arrives; the line below says how much has landed.
                    <span className="pbar" role="progressbar" aria-label="Built-in model download" aria-valuetext="Size unknown">
                      <i style={{ width: "100%", opacity: 0.4 }} />
                    </span>
                  ) : (
                    <span
                      className="pbar"
                      role="progressbar"
                      aria-label="Built-in model download"
                      aria-valuenow={pct}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <i style={{ width: `${pct}%` }} />
                    </span>
                  )}
                  <span className="sub">{downloadLine(model.download)}</span>
                </span>
              )}
              {/* #49: a download that is **not** the saved model is named, because the facts above describe the
                  saved one (the row was added, not selected — 49/Q3). */}
              {addedDownloading && addedNow && (
                <span className="sub tmsub cm-dl">
                  <b>{addedNow.label}</b>
                  {addedPct == null ? (
                    <span className="pbar" role="progressbar" aria-label={`Downloading ${addedNow.label}`} aria-valuetext="Size unknown">
                      <i style={{ width: "100%", opacity: 0.4 }} />
                    </span>
                  ) : (
                    <span
                      className="pbar"
                      role="progressbar"
                      aria-label={`Downloading ${addedNow.label}`}
                      aria-valuenow={addedPct}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <i style={{ width: `${addedPct}%` }} />
                    </span>
                  )}
                  <span>{downloadLine(addedNow.download)}</span>
                  <button
                    type="button"
                    className="btn sm"
                    disabled={acting === "cancel" || gpuBusy}
                    onClick={() => void cancel()}
                  >
                    {acting === "cancel" ? "Cancelling…" : "Cancel"}
                  </button>
                </span>
              )}
              {/* W1: an added model is never the saved one, so its failure/cancellation needs its own line and
                  its own two actions (Q6: retry + remove from list — never a third). */}
              {addedFailed && addedNow && (
                <span className="sub tmsub cm-dl">
                  <b>{addedNow.label}</b>
                  {addedPhase === "cancelled" ? (
                    <span>Download cancelled.</span>
                  ) : (
                    <span className="merr" role="alert">{downloadFailure(addedNow.download)}</span>
                  )}
                  <span className="cm-addacts">
                    <button
                      type="button"
                      className="btn sm"
                      disabled={acting === "download" || busy || gpuBusy}
                      onClick={() => void downloadRow(addedNow.key)}
                    >
                      {acting === "download" ? "Starting…" : addedPhase === "cancelled" ? "Download" : "Retry download"}
                    </button>
                    <button
                      type="button"
                      className="btn sm rmbtn"
                      disabled={acting === "removelist" || busy || gpuBusy}
                      onClick={() => void removeFromList(addedNow.key, addedNow.label)}
                    >
                      {acting === "removelist" ? "Removing…" : "Remove from list"}
                    </button>
                  </span>
                </span>
              )}
              {/* W4: the acknowledgement survives a payload that stops listing the row — it names itself. */}
              {addedReady && (
                <span className="sub tmsub cm-new" role="status">
                  Added — {addedName} is ready to use.
                </span>
              )}
              {model && downloadable && phase === "cancelled" && <span className="sub tmsub">Download cancelled.</span>}
              {model && phase === "failed" && (
                <span className="merr" role="alert">{downloadFailure(model.download)}</span>
              )}
              {runtimeAlert && (
                <span className="merr" role="alert" title={runtimeAlert.raw}>
                  {runtimeAlert.message}
                </span>
              )}
              {saveError && <span className="merr" role="alert">{saveError}</span>}
              {actionError && <span className="merr" role="alert">{actionError}</span>}
              {result && <span className="sub tmsub" role="status">{result}</span>}
              {/* 47c / Q2 = A: a blocked row is selectable, and picking one says what that means. */}
              {unverified && (
                <span className="p47warn" role="status">Not tested on this card yet — it may be slow or fail.</span>
              )}
              {/* 47c: one line per cause — never one per row. */}
              {reasons.map((line) => (
                <span key={line} className="sub tmsub p47lim">{line}</span>
              ))}
              {/* #49: the worker's own sentence for a custom file it would refuse (too big, split, arch). */}
              {model?.custom && model.blockedReason && (
                <span className="p47warn" role="status">{model.blockedReason}</span>
              )}
              {removeBlocked && <span className="sub tmsub p47lim">{removeBlocked}</span>}
              {confirmRemove && model && (
                <div
                  className="confirm tmc"
                  role="alertdialog"
                  aria-label={`Remove ${model.label} from disk`}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setConfirmRemove(false);
                  }}
                >
                  <p>
                    <b>Remove {model.label} from disk?</b>{" "}
                    {frees
                      ? `Frees ${frees}. Your settings and the choice stay.`
                      : "Your settings and the choice stay."}
                  </p>
                  <div className="cbtns">
                    <button type="button" className="btn sm" autoFocus onClick={() => setConfirmRemove(false)}>Cancel</button>
                    <button type="button" className="btn sm dangerfill" disabled={acting === "remove"} onClick={() => void removeModel()}>
                      {acting === "remove" ? "Removing…" : "Remove"}
                    </button>
                  </div>
                </div>
              )}
            </dd>

            {choices.length > 0 && (
              <>
                <dt><label htmlFor="tm-bi-ctx">Context</label></dt>
                <dd>
                  <select
                    id="tm-bi-ctx"
                    ref={ctxSelectRef}
                    className="sel"
                    value={ctxOpen ? "custom" : String(ctxShown ?? "")}
                    aria-describedby="tm-bi-ctx-note"
                    disabled={busy}
                    onChange={(e) => {
                      const v = e.target.value;
                      // 47g: `Custom…` is a panel, not a saved value — the context the worker runs stays as it is.
                      if (v === "custom") {
                        openCtx();
                        return;
                      }
                      const n = Number(v);
                      // The saved preference is what changes (`nCtx` is the worker's running value); compared
                      // with what the row shows, so a pending choice can be re-sent (W2).
                      if (n && n !== ctxShown) void apply({ builtin_n_ctx: n }, { nCtxSaved: n });
                    }}
                  >
                    {choices.map((o) => (
                      <option key={o.nCtx} value={o.nCtx}>{ctxOptionLabel(o)}</option>
                    ))}
                    {/* 47g: an applied typed value is its own option; `Custom…` stays last so choosing it can
                        always re-open the panel (even while the custom value is the one selected). */}
                    {ctxCustom != null && (
                      <option value={ctxCustom}>
                        {model ? ctxCustomLabel(model, builtin, ctxCustom) : `${ctxLabel(ctxCustom)} (custom)`}
                      </option>
                    )}
                    <option value="custom">Custom…</option>
                  </select>
                  <span id="tm-bi-ctx-note" className="sub tmsub">{ctxNote}</span>

                  {ctxPanelOpen && (
                    <div className="p47ctx">
                      <div className="p47ctx-row">
                        <label htmlFor="tm-bi-ctx-k">Context size</label>
                        <span className={`num-in${ctxValid ? "" : " bad"}`}>
                          <input
                            id="tm-bi-ctx-k"
                            type="number"
                            inputMode="numeric"
                            min={Math.round(ctxLimits.min / 1024)}
                            max={Math.round(ctxLimits.max / 1024)}
                            value={ctxDraft}
                            aria-invalid={ctxValid ? undefined : true}
                            aria-describedby="tm-bi-ctx-est"
                            onChange={(e) => {
                              setCtxDraft(e.target.value);
                              setCtxFieldError(null);
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                void applyCtx();
                              } else if (e.key === "Escape") {
                                e.preventDefault();
                                closeCtx();
                              }
                            }}
                          />
                        </span>
                        <span className="p47ctx-k">K</span>
                        <span className="p47ctx-max">{ctxRangeText(builtin)}</span>
                      </div>
                      <span
                        id="tm-bi-ctx-est"
                        className={`p47ctx-est${!ctxValid || ctxOverCard ? " bad" : ""}`}
                        role={!ctxValid ? "alert" : undefined}
                      >
                        {!ctxValid && ctxDraft.trim() !== ""
                          ? ctxRangeSentence(builtin)
                          : ctxEst
                            ? ctxEst.line
                            : ctxRangeText(builtin)}
                      </span>
                      {/* Review W5: the worker's own 507 shape, under the line, without waiting for the 507. */}
                      {ctxEst?.message && <span className="p47ctx-need" role="status">{ctxEst.message}</span>}
                      {ctxEst?.hint && <span className="p47ctx-hint">{ctxEst.hint}</span>}
                      {ctxFieldError && <span className="merr" role="alert">{ctxFieldError}</span>}
                      <div className="p47ctx-acts">
                        <button type="button" className="btn sm" onClick={closeCtx}>Cancel</button>
                        <button
                          type="button"
                          className="btn sm primary"
                          disabled={!ctxCanApply}
                          title={gpuBusy ? "The GPU is transcribing right now." : undefined}
                          onClick={() => void applyCtx()}
                        >
                          {ctxSaving ? "Applying…" : "Apply"}
                        </button>
                      </div>
                    </div>
                  )}

                  {/* 47g: a refused load keeps the old context and offers both ways out. */}
                  {ctxRefused && (
                    <div className="p47ctx-fix">
                      <span className="merr" role="alert">{ctxRefused.text}</span>
                      <span className="cbtns">
                        {!room && (
                          <button
                            type="button"
                            className="btn sm primary"
                            disabled={busy}
                            onClick={() => {
                              setCtxRefused(null);
                              void apply({ unload_whisper: true }, { unloadWhisper: true, risk: false });
                            }}
                          >
                            Turn on Unload Whisper
                          </button>
                        )}
                        <button type="button" className="btn sm" onClick={() => openCtx(ctxRefused.previous)}>
                          Use a smaller context
                        </button>
                      </span>
                    </div>
                  )}
                </dd>
              </>
            )}
          </>
        )}
      </dl>

      {eligible && (
        <>
          <div className={`p44tick${room ? " na" : ""}`}>
            <label>
              <span className="sw2">
                <input
                  type="checkbox"
                  checked={tickOn}
                  disabled={room || busy}
                  aria-label="Unload Whisper while cleaning up"
                  onChange={(e) => {
                    if (e.target.checked) turnOn();
                    else askOff();
                  }}
                />
                <i aria-hidden="true" />
              </span>
              <span>Unload Whisper while cleaning up</span>
            </label>
            <p className="p44why">{why}</p>
          </div>

          {confirmOff && (
            <div
              className="confirm"
              role="alertdialog"
              aria-labelledby="tm-bi-confirm"
              onKeyDown={(e) => {
                if (e.key === "Escape") closeConfirm();
              }}
            >
              <p id="tm-bi-confirm">{whisperLine(builtin, "confirm")}</p>
              <div className="cbtns">
                <button type="button" className="btn sm" autoFocus onClick={closeConfirm}>Cancel</button>
                <button
                  type="button"
                  className="btn sm primary"
                  onClick={() => {
                    closeConfirm();
                    void apply({ unload_whisper: false }, { unloadWhisper: false, risk: true });
                  }}
                >
                  Use anyway
                </button>
              </div>
            </div>
          )}

          {showWarn && (
            <div className="p44warn" role="status">
              <Icon name="alert" />
              <span>Whisper will not be unloaded. A clean-up may fail with &quot;Not enough VRAM&quot;.</span>
              <button type="button" className="link" onClick={turnOn}>Turn it back on</button>
            </div>
          )}

          {(vramShort || plainError) && (
            <div className="p44fix" role="alert">
              <Icon name="alert" />
              <div>
                <b>{vramShort ? "Not enough VRAM to load the clean-up model." : plainError}</b>
                {vramShort && holdsLine && <span>{holdsLine}</span>}
              </div>
              {vramShort && !room && !effectiveOn && (
                <button type="button" className="btn sm primary" disabled={busy} onClick={turnOn}>
                  Turn on Unload Whisper
                </button>
              )}
            </div>
          )}
        </>
      )}

      {!eligible && (
        <Note
          title={builtin.band === "off" ? "Not available on this card" : "Not available here"}
          links={<SourceLinks onPick={onPickSource} />}
        >
          {/* S2: the backend's own reason (it names the fix), never a cause the card guessed. */}
          {unavailableReason(builtin)}
        </Note>
      )}

      {/* 49/Q5 answer A: the entry stays when the band is `off` — the file downloads fine, it just cannot run
          here yet. It is the same quiet link, on its own line under the card's note. */}
      {!eligible && customOn && (
        <div className="cm-facts cm-only">
          <button
            ref={addBtn}
            type="button"
            className="cm-add"
            aria-haspopup="dialog"
            onClick={() => setAddOpen(true)}
          >
            Add model…
          </button>
          {budget && <span className="cm-use">· {budget.line}</span>}
        </div>
      )}

      {addOpen && (
        <AddModelDialog
          custom={custom}
          card={addCard}
          onAdd={addModel}
          onAdded={(row) => {
            setAdded(row);
            setActionError(null);
            setResult(null);
          }}
          onClose={() => setAddOpen(false)}
          trigger={addBtn}
        />
      )}
    </>
  );
}
