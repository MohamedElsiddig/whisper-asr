/**
 * The shipped worker form (Name · Kind · URL · token · model), unchanged since change 17.
 *
 * Extracted from `Workers.tsx` for #50 S2 so both the inline add/edit flow and the setup wizard's
 * "I already run a worker" path render the same component instead of two drifting copies.
 */
import { useEffect, useId, useState } from "react";
import { api } from "../api/client";
import { loadWorkers, setWorkers, useStore } from "../api/store";
import type { WorkerInfo, WorkerInput, WorkerKind, WorkerTest } from "../api/types";
import { idsToModels, ModelCombo } from "./ModelPicker";
import { SaveButton } from "./Buttons";
import { IdleBlock } from "./IdleBlock";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { RELOADED_TEXT, useRemoteDraft } from "../lib/remoteDraft";
import { idleMem, idlePlace } from "../lib/idle";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

interface FormState {
  name: string;
  kind: WorkerKind;
  url: string;
  token: string;
  model: string;
}

// P6: a cloud worker has no URL field (CloudWorkerForm); its key is only here so the record stays total.
export const URL_HINT: Record<WorkerKind, string> = { native: "http://192.168.1.50:9001", openai_compatible: "http://192.168.1.50:9000/v1", cloud: "" };

export function validateWorker(f: FormState): string | null {
  if (!f.name.trim()) return "Give the worker a name.";
  if (!/^https?:\/\/[^\s/]+/.test(f.url.trim())) return "URL must start with http:// or https://";
  if (f.kind === "openai_compatible" && !f.model.trim()) return "Pick or type the model to send.";
  return null;
}

/** `cancelLabel` lets a caller say "Back" without changing the form itself; `onCancel` keeps the dialog open. */
/** #69a: the fields an Edit form can clash on, with the names the note uses. */
const W_FIELDS = { name: "Name", kind: "Kind", url: "URL", model: "Model", token_hint: "Token" } as const;

/** What you changed in the form, against the worker it started from. */
function editedKeys(f: FormState, b: WorkerInfo): string[] {
  const out: string[] = [];
  if (f.name !== b.name) out.push("name");
  if (f.kind !== b.kind) out.push("kind");
  if (f.url !== b.url) out.push("url");
  if ((f.model || "") !== (b.model || "")) out.push("model");
  if (f.token) out.push("token_hint");
  return out;
}

/**
 * `removed` (#69a): the worker was removed elsewhere while this form was open — Save is off and the note offers Close.
 * `initial` is the live row: a clean form follows it, a dirty one keeps your edits and names what changed.
 */
export function WorkerForm({ initial, existing, onDone, cancelLabel = "Cancel", onCancel, removed = false }: { initial?: WorkerInfo; existing?: boolean; onDone: () => void; cancelLabel?: string; onCancel?: () => void; removed?: boolean }) {
  const uid = useId();
  // MI · W1: the idle block's memory wording follows the hardware (host platform for the built-in worker).
  const hostPlatform = useStore((s) => s.host?.platform ?? null);
  const [f, setF] = useState<FormState>({
    name: initial?.name ?? "",
    kind: initial?.kind ?? "openai_compatible",
    url: initial?.url ?? "",
    token: "",
    model: initial?.model ?? "",
  });
  const [show, setShow] = useState(false);
  const [test, setTest] = useState<WorkerTest | null>(null);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [models, setModels] = useState<string[] | null>(null);
  const [modelsLoading, setModelsLoading] = useState(false);
  // #69a: the snapshot this form started from (a clean form follows the live row; a dirty one keeps it).
  const rd = useRemoteDraft(existing ? (removed ? null : initial ?? null) : null, (b) => !!b && editedKeys(f, b).length > 0, {
    fields: W_FIELDS,
    edited: (b: WorkerInfo) => editedKeys(f, b),
    removable: !!existing,
  });
  const base = existing ? rd.base ?? initial ?? null : null;
  useEffect(() => {
    if (!existing || !rd.base) return;
    const b = rd.base;
    setF((x) => ({ ...x, name: b.name, kind: b.kind, url: b.url, model: b.model ?? "", token: rd.reloaded ? "" : x.token }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rd.base]);
  const [note, setNote] = useState<string | null>(null);
  const upd = (k: keyof FormState, v: string) => {
    setF((x) => ({ ...x, [k]: v }));
    setErr(null);
    setNote(null);
    if (k === "url" || k === "token" || k === "kind") setTest(null);
  };
  const oai = f.kind === "openai_compatible";

  // Saved OpenAI-compatible worker: model list comes from the server.
  useEffect(() => {
    if (!existing || !initial || initial.kind !== "openai_compatible") return;
    setModelsLoading(true);
    api
      .workerModels(initial.id)
      .then((r) => setModels(r.models), () => setModels(null))
      .finally(() => setModelsLoading(false));
  }, [existing, initial]);

  const body = (): WorkerInput => ({
    name: f.name.trim(),
    kind: f.kind,
    url: f.url.trim(),
    ...(f.token ? { token: f.token } : {}),
    ...(oai ? { model: f.model.trim() || null } : { model: null }),
  });
  /** An edit sends only what you changed (PATCH): a field changed elsewhere that you didn't touch survives Save. */
  const patchBody = (): Partial<WorkerInput> => {
    const full = body();
    if (!base) return full;
    const keys = new Set(editedKeys(f, base));
    const out: Partial<WorkerInput> = {};
    if (keys.has("name")) out.name = full.name;
    if (keys.has("kind")) out.kind = full.kind;
    if (keys.has("url")) out.url = full.url;
    // S7: a model is only sent for an OpenAI-compatible worker (a kind switched to native sends none).
    if (oai && (keys.has("model") || keys.has("kind"))) out.model = full.model;
    if (full.token) out.token = full.token;
    return out;
  };

  async function runTest() {
    if (!/^https?:\/\//.test(f.url.trim())) return setErr("URL must start with http:// or https://");
    setTesting(true);
    setErr(null);
    try {
      // Unsaved changes are tested from the form body; an untouched saved worker uses its stored token.
      const t = existing && initial && !f.token && f.url.trim() === initial.url ? await api.testWorker(initial.id) : await api.testWorkerDraft(body());
      setTest(t);
      if (t.models?.length) setModels(t.models);
      if (oai && !f.model && t.models?.length) setF((x) => ({ ...x, model: t.models![0] }));
    } catch (e) {
      setTest({ ok: false, latency_ms: null, error: errText(e) });
    } finally {
      setTesting(false);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const v = validateWorker(f);
    if (v) return setErr(v);
    setSaving(true);
    try {
      if (removed) return;
      const w = existing && initial ? await api.updateWorker(initial.id, patchBody()) : await api.addWorker(body());
      if (existing) rd.adopt(w);
      setWorkers((list) => (list.some((x) => x.id === w.id) ? list.map((x) => (x.id === w.id ? w : x)) : [...list, w]));
      loadWorkers(true);
      onDone();
    } catch (e2) {
      setErr(errText(e2));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="wform" onSubmit={save} aria-label={existing ? `Edit ${initial?.name}` : "Add worker"} noValidate>
      <ChangedElsewhere
        show={existing && (rd.removed || rd.changed.length > 0)}
          changed={rd.changed}
          overlap={rd.overlap}
          removed={rd.removed}
          onReload={() => {
            rd.reload();
            setErr(null);
            setNote(RELOADED_TEXT);
          }}
          onClose={onCancel ?? onDone}
          what="this worker"
          noun="fields"
          thing="worker"
        />
      <label className="fl" htmlFor={`${uid}-n`}>
        <span>Name</span>
        <span className="field"><input id={`${uid}-n`} type="text" value={f.name} onChange={(e) => upd("name", e.target.value)} placeholder="Studio PC" autoFocus /></span>
      </label>
      <div className="fl">
        <span id={`${uid}-k`}>Kind</span>
        <div className="seg" role="group" aria-labelledby={`${uid}-k`}>
          <button type="button" aria-pressed={f.kind === "native"} onClick={() => upd("kind", "native")} disabled={initial?.builtin}>Native worker</button>
          <button type="button" aria-pressed={oai} onClick={() => upd("kind", "openai_compatible")} disabled={initial?.builtin}>OpenAI-compatible</button>
        </div>
      </div>
      <label className="fl wide" htmlFor={`${uid}-u`}>
        <span>URL</span>
        <span className="field"><input id={`${uid}-u`} type="url" className="mono" value={f.url} onChange={(e) => upd("url", e.target.value)} placeholder={URL_HINT[f.kind]} spellCheck={false} /></span>
      </label>
      <label className="fl" htmlFor={`${uid}-t`}>
        <span>{oai ? "API key" : "Worker token"} {existing && initial?.has_token && <small>saved {initial.token_hint} · leave empty to keep</small>}</span>
        <span className="field">
          <input id={`${uid}-t`} type={show ? "text" : "password"} className="mono" value={f.token} onChange={(e) => upd("token", e.target.value)} autoComplete="off" spellCheck={false} placeholder={oai ? "optional" : "X-Worker-Token"} />
          <button type="button" className="show" aria-controls={`${uid}-t`} aria-pressed={show} onClick={() => setShow((s) => !s)}>{show ? "Hide" : "Show"}</button>
        </span>
      </label>
      {oai && (
        <div className="fl">
          <span>Model <small>from /v1/models</small></span>
          <ModelCombo
            label={f.name || "Worker"}
            value={f.model}
            data={models ? { models: idsToModels(models) } : null}
            loading={modelsLoading}
            error={null}
            onCommit={(m) => upd("model", m)}
            lockedText={!models && !modelsLoading && !f.model ? "Test connection to load models" : undefined}
          />
        </div>
      )}
      {/* MI · #64n: a saved worker that manages its own models gets the same Unload when idle block (saved on change,
          apart from this form's Save). A plain OpenAI-compatible server keeps its own residency. */}
      {existing && initial && (initial.kind === "native" || initial.models_capable) && (
        <div className="fl idlefl">
          <span>Unload when idle <small>saved on change</small></span>
          <IdleBlock workerId={initial.id} place={idlePlace(initial, hostPlatform)} mem={idleMem(initial, hostPlatform)} />
        </div>
      )}
      <div className="facts">
        <button type="button" className="btn sm" onClick={runTest} disabled={testing}>
          {testing && <span className="spin" aria-hidden="true" />}Test connection
        </button>
        <span aria-live="polite">{test && <span className={`tres ${test.ok ? "ok" : "bad"}`}>{testText(test)}{test.ok && test.device ? ` · ${test.device}` : ""}</span>}</span>
        {err && <span className="tres bad" role="alert">{err}</span>}
        {note && !err && <span className="smsg ok" role="status">{note}</span>}
        <span className="sp" />
        <button type="button" className="btn sm" onClick={onCancel ?? onDone}>{cancelLabel}</button>
        {rd.removed ? (
          // #69a: removed elsewhere — nothing to save to.
          <button type="button" className="btn sm" disabled>Save</button>
        ) : (
          <SaveButton
            type="submit"
            dirty={existing && base ? editedKeys(f, base).length > 0 : !!(f.name.trim() || f.url.trim())}
            busy={saving}
            cleanLabel={existing ? "✓ Saved" : "Save"}
          />
        )}
      </div>
    </form>
  );
}

export function testText(t: WorkerTest): string {
  if (!t.ok) return `✗ ${t.error || "unreachable"}`;
  const parts = ["✓ reachable"];
  if (t.models?.length) parts.push(`${t.models.length} ${t.models.length === 1 ? "model" : "models"}`);
  if (t.latency_ms != null) parts.push(`${Math.round(t.latency_ms)} ms`);
  return parts.join(" · ");
}
