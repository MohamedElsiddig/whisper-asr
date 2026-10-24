import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { getState, loadSettings, setSettings, useStore } from "../api/store";
import type { TextModelPatch, TextModelProbe, TextModelSource, TextModelState, TextModelTest } from "../api/types";
import { Icon } from "./Icons";
import { ModelCombo, type ComboData } from "./ModelPicker";
import { fmtGB, relTime } from "../lib/format";
import { useHostPlatform } from "../lib/platform";
import {
  BUILTIN_REASON,
  DOT_WORD,
  SOURCE_IDS,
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
} from "../lib/textmodel";

/**
 * Design change 37 (approved): the **Text model** card on System → Wording. One source at a time
 * (LM Studio · Ollama · Built-in · Cloud); saves on change, like the Vocabulary card beside it.
 *
 * `GET /api/textmodel` on mount makes no request to any model. Detection (`/models`) is asked for the two
 * local sources and, when selected, the built-in — never the cloud on page load (that would use the owner's
 * provider key, exactly what the app avoids elsewhere). `Test` is the only call that costs anything.
 */

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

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

/** "metal · mlx-lm" → "MLX" (the one word the card shows). */
const runtimeLabel = (runtime: string | null | undefined) => (runtime && /mlx/i.test(runtime) ? "MLX" : runtime || "MLX");

export function TextModelCard() {
  const settings = useStore((s) => s.settings);
  const providers = useStore((s) => s.providers);
  const platform = useHostPlatform();
  const [state, setState] = useState<TextModelState | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [reload, setReload] = useState(0);
  const [probes, setProbes] = useState<Partial<Record<TextModelSource, TextModelProbe>>>({});
  const probeRef = useRef<Partial<Record<TextModelSource, TextModelProbe>>>({});
  const [probing, setProbing] = useState<Partial<Record<TextModelSource, boolean>>>({});
  const [probeErr, setProbeErr] = useState<Partial<Record<TextModelSource, string>>>({});
  const [busy, setBusy] = useState(false);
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
  const alive = useRef(true);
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
        // The two local dots (localhost only, cached 60 s on the server), plus the built-in when selected.
        void probe("lmstudio");
        void probe("ollama");
        if (next.source === "builtin") void probe("builtin");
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
   */
  function save(patch: TextModelPatch, optimistic?: Partial<TextModelState>): Promise<boolean> {
    if (!state) return Promise.resolve(false);
    const prevSource = state.source;
    // What this patch replaces, captured before the optimistic update: a failed save puts back only its own
    // fields, so an older save that already succeeded is never reverted by a newer one that failed.
    const before: Partial<TextModelState> = {};
    for (const key of Object.keys(patch)) {
      (before as Record<string, unknown>)[key] = (state as unknown as Record<string, unknown>)[key];
    }
    const ticket = ++saveTicket.current;
    saveLatest.current = ticket;
    if (optimistic) setState((cur) => (cur ? { ...cur, ...optimistic } : cur));
    setSaveErr(null);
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
        if (st.source !== prevSource) {
          if (st.source === "builtin") void probe("builtin", true);
          else if (st.source !== "cloud") void probe(st.source, true);
        }
        return true;
      } catch (e) {
        if (!alive.current) return false;
        // A superseded save never puts its old value back: the newer answer is what the card shows.
        if (ticket === saveLatest.current) setState((cur) => (cur ? { ...cur, ...before } : cur));
        setSaveErr({ patch, text: `Couldn't save the text model. ${errText(e)}` });
        return false;
      } finally {
        if (alive.current && ticket === saveLatest.current) setBusy(false);
      }
    });
    saveChain.current = run.catch(() => false);
    inFlight.current = saveChain.current;
    return run;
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
      const r = await api.testTextModel(confirmCloud);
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

  const pill = state ? pillFor(state, probes, tested) : null;
  const currentTest = tested && state && tested.source === state.source ? tested : null;
  const builtinAvailable = !!state && sourceInfo(state, "builtin").available;
  const builtinInfo = probes.builtin?.info;
  const builtinInstalled = !!builtinInfo?.installed;
  const localRunning = probeNow?.running === true;
  const localModels = probeModels(probeNow);
  const cloudAvailable = !!state && sourceInfo(state, "cloud").available;
  const isLocal = source === "lmstudio" || source === "ollama";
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

  const canTest =
    !!state &&
    !busy &&
    !testing &&
    (source === "builtin"
      ? builtinAvailable && builtinInstalled
      : source === "cloud"
        ? state.cloud_allowed && cloudAvailable && !!state.model
        : localRunning && !!modelShown);
  const canRefresh = !!state && !(source === "builtin" && !builtinAvailable);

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
      if (!builtinAvailable) return null;
      if (!builtinInstalled) return null;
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
      if (!builtinAvailable) return "";
      const idle = builtinInfo?.idle_unload_min;
      return `Loaded when a clean-up starts and unloaded after ${idle ?? 5} minutes idle, so it doesn't hold memory.`;
    }
    if (probeNow && !probeNow.running) return "";
    return "Clean up sends the transcript lines to this model. Nothing else leaves this machine.";
  })();

  const pillClass = pill ? (pill.tone === "ok" ? "ok" : pill.tone === "warn" ? "warn" : pill.tone === "bad" ? "bad" : "neutral") : "";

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

  return (
    <section className="card tmodel" id="tmcard" aria-labelledby="h-tmodel">
      <div className="ch">
        <h2 id="h-tmodel">Text model</h2>
        <span className="note left">cleans up and translates a transcript</span>
        <span className="end">
          {pill && (
            <span className={`pill ${pillClass}`}>
              {pill.tone === "ok" && <Dot state="ok" />}
              {pill.text}
            </span>
          )}
        </span>
      </div>

      {status === "loading" && <div className="hint" aria-busy="true">Loading the text model…</div>}

      {status === "error" && (
        <div className="fbar" role="alert">
          <span className="msg err">Couldn&apos;t load the text model.</span>
          <span className="cbtns">
            <button type="button" className="btn sm" onClick={() => setReload((n) => n + 1)}>Retry</button>
          </span>
        </div>
      )}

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
                      onChange={(e) => setBaseDraft({ source, value: e.target.value })}
                      onBlur={() => void commitBase()}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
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
              {localRunning && localModels.length === 0 && (
                <div className="tmnote">
                  <Icon name="alert" />
                  <div>
                    No models found at <code>{state.base_url ?? probeNow?.base_url ?? ""}</code> — check the Base URL and press Refresh.
                  </div>
                </div>
              )}
              {probes.lmstudio && probes.ollama && !probes.lmstudio.running && !probes.ollama.running && (
                <Note title="Nothing is running on this machine">
                  Start LM Studio or Ollama — Whisper ASR looks for both automatically. The built-in model runs on the Mac only.
                </Note>
              )}
              {probeErr[source] && (
                <div className="fbar" role="alert">
                  <span className="msg err">✗ {probeErrorText(probeErr[source])}</span>
                  <span className="cbtns">
                    <button type="button" className="btn sm" onClick={() => void probe(source, true)}>Retry</button>
                  </span>
                </div>
              )}
            </>
          )}

          {/* Built-in: Mac only (D1 = A) */}
          {source === "builtin" && (
            <>
              {!builtinAvailable ? (
                <Note
                  title="Built-in runs on the Mac"
                  links={
                    <>
                      <button type="button" className="link" onClick={() => pickSource("lmstudio")}>Use LM Studio</button>
                      <button type="button" className="link" onClick={() => pickSource("ollama")}>Use Ollama</button>
                    </>
                  }
                >
                  {BUILTIN_REASON.replace(/^Built-in runs on the Mac\.\s*/, "")}
                </Note>
              ) : (
                <>
                  <dl className="kv tm">
                    <dt>Model</dt>
                    <dd>
                      <span className="pid tmid">{builtinInfo?.model ?? "mlx-community/Qwen2.5-3B-Instruct-4bit"}</span>
                      <span className="sub">
                        {[builtinInstalled ? "installed" : "not installed", builtinInfo?.size_bytes ? `${fmtGB(builtinInfo.size_bytes)} GB` : "", runtimeLabel(builtinInfo?.runtime)]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </dd>
                    <dt>Runs on</dt>
                    <dd>
                      <span className="sub">
                        this Mac{builtinInfo?.loaded ? " · loaded now" : " · loaded when needed"}
                      </span>
                    </dd>
                  </dl>
                  {probes.builtin && !builtinInstalled && (
                    <Note title="Not downloaded yet">
                      The built-in model is not on this Mac yet. It has to be on the worker before a clean-up can
                      use it, then Refresh.
                      {builtinInfo?.path && <div className="tm-path"><code>{builtinInfo.path}</code></div>}
                    </Note>
                  )}
                </>
              )}
            </>
          )}

          {/* Cloud: opt-in, and asked again on every clean-up (D3) */}
          {source === "cloud" && (
            <>
              {!cloudAvailable ? (
                <Note
                  title="No cloud provider"
                  links={<a className="link" href="#/system?tab=docs">Open Providers</a>}
                >
                  {sourceInfo(state, "cloud").reason ?? "No cloud provider with an API key is saved (System → Providers)."}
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
                        value={state.provider_id ?? ""}
                        disabled={!state.cloud_allowed}
                        onChange={(e) => void save({ provider_id: e.target.value }, { provider_id: e.target.value || null })}
                      >
                        <option value="">First saved provider</option>
                        {cloudChoices.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                        {state.provider_id && !cloudChoices.some((p) => p.id === state.provider_id) && (
                          <option value={state.provider_id}>{cloudRow?.label ?? state.provider_id}</option>
                        )}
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

          {(footMessage || canTest || canRefresh) && (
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
                    onClick={() => {
                      setTested(null);
                      setReload((n) => n + 1);
                      void probe(source, true);
                    }}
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
    </section>
  );
}

/** Change 38: where Clean up lives (it runs on a finished transcript, not from here). */
export function CleanUpCard() {
  return (
    <section className="card" aria-labelledby="h-clean">
      <div className="ch">
        <h2 id="h-clean">Clean up</h2>
      </div>
      <div className="hint">
        Open a finished transcript → <b>Text</b> → <b>Clean up transcript</b>. The original is kept —
        switch <b>Original / Cleaned</b> to compare, and exports and documents follow the switch.
      </div>
    </section>
  );
}
