/**
 * P6 (#67a2–a4, approved 6 Nov): the cloud worker form — Service [Groq │ OpenAI] · API key (or "Use my saved OpenAI
 * key", copied on the server) · Model cards from `GET /api/workers/cloud/catalogue` · Name · privacy note · How this
 * works · Test · Back / Add Groq. No URL field: the server derives it from the service. Also the Edit form of a cloud
 * row (the service is fixed there: a row can't move between providers).
 */
import { useEffect, useId, useMemo, useState } from "react";
import { api } from "../api/client";
import { loadProviders, loadWorkers, setWorkers, useStore } from "../api/store";
import type { CloudCatalogueModel, CloudProviderId, WorkerInfo, WorkerInput, WorkerTest } from "../api/types";
import { cloudTestText, deprecatedText, fmtUsdHour, KEY_HINT, KEY_PLACEHOLDER, PROVIDER_LABEL, providerOf, useCloudCatalogue } from "../lib/cloud";
import { SaveButton } from "./Buttons";
import { PrivacyNote } from "./Cloud";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** What each catalogue model is for, in the card's grey words (spec 67a2/67a3). */
const MODEL_SUB: Record<string, string> = {
  "whisper-large-v3-turbo": "fast · most recordings",
  "whisper-large-v3": "more accurate, slower",
  "gpt-4o-mini-transcribe": "cheapest",
  "gpt-4o-transcribe": "most accurate",
};

type Chip = { k: "ok" | "warn" | "bad" | ""; t: string };
export function modelChips(m: CloudCatalogueModel): Chip[] {
  const out: Chip[] = [m.segments ? { k: "ok", t: "line timestamps" } : { k: "warn", t: "timestamps approximate (±30 s)" }];
  const price = fmtUsdHour(m.usd_per_hour);
  if (price) out.push({ k: "", t: `${price} per hour` });
  if (m.deprecated) out.push({ k: "bad", t: deprecatedText(m.id) });
  return out;
}

export function CloudWorkerForm({ initial, onDone, onCancel, cancelLabel = "Back" }: { initial?: WorkerInfo; onDone: (w?: WorkerInfo) => void; onCancel?: () => void; cancelLabel?: string }) {
  const uid = useId();
  const editing = !!initial;
  const cat = useCloudCatalogue();
  const providers = useStore((s) => s.providers);
  useEffect(() => {
    if (!providers) void loadProviders();
  }, [providers]);
  const saved = (providers ?? []).find((p) => p.kind === "openai" && p.has_key && p.enabled !== false) ?? null;

  const [prov, setProv] = useState<CloudProviderId>(providerOf(initial) ?? "groq");
  const [token, setToken] = useState("");
  const [show, setShow] = useState(false);
  const [useSaved, setUseSaved] = useState(false);
  const [model, setModel] = useState(initial?.model ?? "");
  const [name, setName] = useState(initial?.name ?? "Groq");
  const [nameTouched, setNameTouched] = useState(editing);
  const [test, setTest] = useState<WorkerTest | null>(null);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const entry = cat.data?.providers.find((p) => p.id === prov) ?? null;
  // Current models first, cheapest first; a deprecated one last (never the pre-selected pick).
  const models = useMemo(() => {
    const list = [...(entry?.models ?? [])].sort((a, b) => Number(!!a.deprecated) - Number(!!b.deprecated) || (a.usd_per_hour ?? 1e9) - (b.usd_per_hour ?? 1e9));
    // Review W5: a saved row whose model is not in the catalogue (free text) keeps it as its own "custom" card.
    const own = initial?.model;
    if (entry && own && !list.some((m) => m.id === own))
      list.push({ id: own, segments: initial?.cloud?.timestamps === "segment", translate: false, prompt: true, max_sec: null, usd_per_hour: initial?.cloud?.usd_per_hour ?? null, min_billed_sec: 0, custom: true } as CloudCatalogueModel & { custom: true });
    return list;
  }, [entry, initial]);
  const L = PROVIDER_LABEL[prov];
  const savedOn = prov === "openai" && useSaved && !!saved;

  // Adding: the first catalogue model is the pick until the owner chooses one (also after switching the service).
  // Editing keeps the row's own model (review W5).
  useEffect(() => {
    if (!editing && models.length && !models.some((m) => m.id === model)) setModel(models[0].id);
  }, [editing, models, model]);

  const pickProvider = (p: CloudProviderId) => {
    if (editing || p === prov) return;
    setProv(p);
    setModel("");
    setTest(null);
    setErr(null);
    if (p !== "openai") setUseSaved(false);
    if (!nameTouched) setName(PROVIDER_LABEL[p]);
  };

  const body = (): WorkerInput => ({
    name: name.trim() || L,
    kind: "cloud",
    url: "",
    provider: prov,
    model,
    ...(savedOn && saved ? { key_from_provider: saved.id } : token.trim() ? { token: token.trim() } : {}),
  });

  async function runTest() {
    setErr(null);
    if (!model) return setErr("Pick a model first.");
    setTesting(true);
    try {
      // Review W4: a saved row with no new key typed is tested with its stored key (the browser never has it),
      // whatever model is picked in the form.
      const t = editing && initial && !token.trim() && !savedOn ? await api.testWorker(initial.id) : await api.testWorkerDraft(body());
      setTest(t);
      if (editing) loadWorkers(true);
    } catch (e) {
      setTest({ ok: false, latency_ms: null, error: errText(e) });
    } finally {
      setTesting(false);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    if (!model) return setErr("Pick a model.");
    if (!editing && !token.trim() && !savedOn) return setErr(`Paste your ${L} API key.`);
    setSaving(true);
    try {
      const b = body();
      const w = editing && initial
        ? await api.updateWorker(initial.id, { name: b.name, model: b.model, ...(b.token ? { token: b.token } : {}), ...(b.key_from_provider ? { key_from_provider: b.key_from_provider } : {}) })
        : await api.addWorker(b);
      setToken(""); // the key is sent once and never kept in the page
      setWorkers((list) => (list.some((x) => x.id === w.id) ? list.map((x) => (x.id === w.id ? w : x)) : [...list, w]));
      loadWorkers(true);
      onDone(w);
    } catch (e2) {
      setErr(errText(e2));
    } finally {
      setSaving(false);
    }
  }

  const res = test ? cloudTestText(test, prov) : null;
  const dirty = editing && initial ? name !== initial.name || model !== initial.model || !!token.trim() || savedOn : true;

  return (
    <form className="wform cl-form" onSubmit={save} aria-label={editing ? `Edit ${initial?.name}` : "Add a cloud service"} noValidate>
      <div className="fl">
        <span id={`${uid}-svc`}>Service</span>
        <div className="seg" role="group" aria-labelledby={`${uid}-svc`}>
          {(["groq", "openai"] as const).map((p) => (
            <button key={p} type="button" aria-pressed={prov === p} disabled={editing && prov !== p} onClick={() => pickProvider(p)}>
              {PROVIDER_LABEL[p]}
            </button>
          ))}
        </div>
      </div>
      {prov === "openai" && saved && (
        <label className="cl-usekey">
          <input type="checkbox" checked={useSaved} onChange={(e) => { setUseSaved(e.target.checked); setTest(null); }} />
          <span>
            Use my saved OpenAI key
            <small>The key from Text &amp; documents → Documents ({saved.key_hint ?? "••••"}). It is copied on the server and never shown here.</small>
          </span>
        </label>
      )}
      <div className="fl">
        {/* The title labels the input; with the saved key there is no input, only the sentence. */}
        {savedOn ? (
          <span id={`${uid}-kl`}>API key</span>
        ) : (
          <label htmlFor={`${uid}-k`}>
            API key <small>{editing && initial?.has_token ? `saved ${initial.token_hint ?? "••••"} · leave empty to keep` : KEY_HINT[prov]}</small>
          </label>
        )}
        {savedOn ? (
          <span className="field cl-off" role="note" aria-labelledby={`${uid}-kl`}>Uses the Documents OpenAI key {saved?.key_hint ?? "••••"} — copied when you save</span>
        ) : (
          <span className="field">
            <input
              id={`${uid}-k`}
              type={show ? "text" : "password"}
              className="mono"
              value={token}
              onChange={(e) => { setToken(e.target.value); setTest(null); setErr(null); }}
              placeholder={KEY_PLACEHOLDER[prov]}
              autoComplete="new-password"
              spellCheck={false}
              autoFocus={!editing}
            />
            <button type="button" className="show" aria-controls={`${uid}-k`} aria-pressed={show} aria-label={show ? "Hide the key" : "Show the key"} onClick={() => setShow((s) => !s)}>{show ? "Hide" : "Show"}</button>
          </span>
        )}
      </div>
      <div className="fl">
        <span id={`${uid}-ml`}>Model <small>prices are the provider's list price, an estimate</small></span>
        {cat.error ? (
          <span className="tres bad" role="alert">
            Couldn't load the model list: {cat.error} <button type="button" className="btn sm" onClick={cat.retry}>Retry</button>
          </span>
        ) : !cat.data ? (
          <span className="tres none" aria-busy="true">Loading models…</span>
        ) : (
          <div className="cl-models" role="radiogroup" aria-labelledby={`${uid}-ml`}>
            {models.map((m) => (
              <label key={m.id} className={`cl-mrow${m.id === model ? " on" : ""}${m.deprecated ? " dep" : ""}`}>
                <input type="radio" name={`${uid}-m`} value={m.id} checked={m.id === model} onChange={() => { setModel(m.id); setTest(null); }} />
                <span className="cl-mn">
                  <code>{m.id}</code>
                  {(MODEL_SUB[m.id] || "custom" in m) && <span className="cl-sub">{MODEL_SUB[m.id] ?? "custom · set before"}</span>}
                </span>
                <span className="cl-cs">
                  {modelChips(m).map((c) => <span key={c.t} className={`jchip${c.k ? ` ${c.k}` : ""}`}>{c.t}</span>)}
                </span>
              </label>
            ))}
          </div>
        )}
      </div>
      <label className="fl" htmlFor={`${uid}-n`}>
        <span>Name</span>
        <span className="field"><input id={`${uid}-n`} type="text" value={name} maxLength={80} onChange={(e) => { setName(e.target.value); setNameTouched(true); }} /></span>
      </label>
      <PrivacyNote provider={L} region={entry?.region ?? "US"} />
      <details className="cl-how">
        <summary>How this works</summary>
        <p>
          {L} is used only when you pick it in New transcription, or make it the default for new transcriptions. Live, dictation, Home Assistant, MCP and the
          API always stay on your own machines. If {L} fails, the job stops and offers Run on This Mac; it never switches by itself.
        </p>
      </details>
      <div className="cl-testrow">
        <button type="button" className="btn sm" onClick={() => void runTest()} disabled={testing}>
          {testing && <span className="spin" aria-hidden="true" />}Test
        </button>
        <span aria-live="polite">
          {res ? (
            <span className={`tres ${res.ok ? "ok" : "bad"}`}>{res.text}</span>
          ) : (
            <span className="tres none">Not tested yet — Test is free and sends no audio</span>
          )}
        </span>
      </div>
      <div className="facts">
        {err && <span className="tres bad" role="alert">{err}</span>}
        <span className="sp" />
        <button type="button" className="btn sm" onClick={() => (onCancel ?? onDone)()}>{cancelLabel}</button>
        {editing ? (
          <SaveButton type="submit" dirty={dirty} busy={saving} cleanLabel="✓ Saved" />
        ) : (
          <button type="submit" className="btn sm primary" disabled={saving}>
            {saving && <span className="spin" aria-hidden="true" />}Add {L}
          </button>
        )}
      </div>
    </form>
  );
}
