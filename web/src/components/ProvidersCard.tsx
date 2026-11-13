import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { loadProviders, setProviders, useStore } from "../api/store";
import type { Provider, ProviderKind } from "../api/types";
import { relTime } from "../lib/format";
import { initials, KIND_INFO, kindLabel, usable } from "../lib/providers";
import { clearProviderModels, fetchProviderModels, ModelPicker } from "./ModelPicker";
import { AddButton, SaveButton } from "./Buttons";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { SkeletonRows, SysError } from "./SysStates";
import { RELOADED_TEXT, useRemoteDraft } from "../lib/remoteDraft";
import { keyFormat, useKeyCheck } from "../lib/keys";
import { OPENCODE_NO_CHECK, providerRunner } from "../lib/keyCheck";
import { KeyStatus } from "./KeyStatus";

/** #69a: the provider editor's fields, named in the "Changed elsewhere" note. */
const P_FIELDS = { label: "Label", base_url: "Base URL", key_hint: "API key" } as const;

const BUILTIN: ProviderKind[] = ["anthropic", "openai", "opencode_zen", "opencode_go"];
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** A row is either a saved provider or a not-yet-saved built-in kind (no key yet). */
type Row = { p: Provider; virtual: boolean; key: string };

function virtualProvider(kind: ProviderKind): Provider {
  const k = KIND_INFO[kind];
  return {
    id: `new:${kind}`,
    kind,
    label: k.label,
    base_url: k.base_url,
    model: kind === "anthropic" ? "claude-opus-5-5" : "",
    has_key: false,
    key_hint: null,
    is_default: false,
    enabled: true,
    last_test: null,
  };
}

const URL_OK = /^https?:\/\/\S+$/;

/**
 * The key field plus its status line (A65): the format is judged at once, and a free live check runs once the value
 * rests for 800 ms. `baseUrl` is the custom endpoint (the check waits for a valid one).
 */
function KeyField({ id, label, value, onChange, autoFocus, kind, baseUrl, providerId }: { id: string; label: string; value: string; onChange: (v: string) => void; autoFocus?: boolean; kind: ProviderKind; baseUrl?: string; providerId?: string }) {
  const [show, setShow] = useState(false);
  const url = baseUrl?.trim();
  const custom = kind === "openai_compatible";
  const { fmt, live } = useKeyCheck({
    kind,
    value,
    extra: `${providerId ?? ""}|${url ?? ""}`,
    enabled: !custom || (!!url && URL_OK.test(url)),
    noCheck: OPENCODE_NO_CHECK,
    run: providerRunner(kind, value, custom ? { baseUrl: url, providerId } : undefined),
  });
  return (
    <>
      <label className="field" htmlFor={id}>
        <span className="sr">{label}</span>
        <input id={id} type={show ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)} autoComplete="off" spellCheck={false} autoFocus={autoFocus} placeholder="paste API key" aria-invalid={fmt.state === "bad"} aria-describedby={`${id}-st`} />
        <button type="button" className="show" aria-controls={id} aria-pressed={show} onClick={() => setShow((s) => !s)}>
          {show ? "Hide" : "Show"}
        </button>
      </label>
      <KeyStatus id={`${id}-st`} fmt={fmt} live={live} onStrip={onChange} />
    </>
  );
}

function TestResult({ p, ms, rejected }: { p: Provider; ms: number | null; rejected?: boolean }) {
  if (!p.has_key) return <span className="tres none">add a key first</span>;
  if (rejected) return <span className="tres bad">✗ key rejected</span>;
  const t = p.last_test;
  if (!t) return <span className="tres none">not tested</span>;
  if (t.ok) return <span className="tres ok">✓ ok · {ms != null ? `${(ms / 1000).toFixed(1)} s` : relTime(t.at)}</span>;
  return <span className="tres bad" title={t.error ?? undefined}>✗ {t.error ?? "failed"}</span>;
}

function ProviderRow({ row }: { row: Row }) {
  const { p, virtual } = row;
  const uid = useId();
  const [editing, setEditing] = useState(false);
  const [key, setKey] = useState("");
  const [label, setLabel] = useState(p.label);
  const [baseUrl, setBaseUrl] = useState(p.base_url ?? "");
  const [rejected, setRejected] = useState(false);
  const creating = useRef<Promise<Provider | undefined> | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "test" | "remove" | "model" | "default">("");
  const [err, setErr] = useState<string | null>(null);
  const [ms, setMs] = useState<number | null>(null);
  const custom = p.kind === "openai_compatible";
  const tag = KIND_INFO[p.kind]?.tag;
  const [note, setNote] = useState<string | null>(null);
  /** What you changed in the editor, against the provider it started from. */
  const editedOf = (b: Provider) => {
    const out: string[] = [];
    if (custom && label.trim() !== b.label) out.push("label");
    if (custom && baseUrl.trim() !== (b.base_url ?? "")) out.push("base_url");
    if (key.trim()) out.push("key_hint");
    return out;
  };
  // #69a: the editor keeps your typing when the provider changes elsewhere, and names what moved. A saved built-in
  // row that turns back into its unsaved placeholder (or a custom row's id gone) was removed elsewhere.
  const rd = useRemoteDraft(virtual ? null : p, (b) => editing && !!b && editedOf(b).length > 0, {
    fields: P_FIELDS,
    edited: (b: Provider) => editedOf(b),
    removable: true,
  });
  useEffect(() => {
    const b = rd.base;
    if (!b) return;
    setLabel(b.label);
    setBaseUrl(b.base_url ?? "");
    if (rd.reloaded) setKey("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rd.base]);

  const replace = (n: Provider) => setProviders((list) => (list.some((x) => x.id === n.id) ? list.map((x) => (x.id === n.id ? n : x)) : [...list, n]));

  async function run<T>(what: typeof busy, fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(what);
    setErr(null);
    try {
      return await fn();
    } catch (e) {
      setErr(errText(e));
      return undefined;
    } finally {
      setBusy("");
    }
  }

  /** Unsaved built-in row → create it ({kind}, optional model) so picks persist and the list endpoint exists. */
  function ensure(model?: string): Promise<Provider | undefined> {
    if (!virtual) return Promise.resolve(p);
    if (!creating.current)
      creating.current = api
        .addProvider({ kind: p.kind, ...(model ? { model } : {}) })
        .then((n) => {
          replace(n);
          return n;
        })
        .catch((e) => {
          setErr(errText(e));
          creating.current = null;
          return undefined;
        });
    return creating.current;
  }

  /** After a key is saved or replaced, show the models available to that key. */
  async function refreshAfterKey(n: Provider) {
    clearProviderModels(n.id);
    if (!n.has_key) return setRejected(false);
    const r = await fetchProviderModels(n.id, true);
    setRejected(!r.ok && r.status === 409);
  }

  async function saveKey() {
    if (!key.trim() && !(custom && !virtual)) return setErr("Paste an API key first.");
    if (custom && !/^https?:\/\/\S+$/.test(baseUrl.trim())) return setErr("Base URL must start with http:// or https://");
    const n = await run("save", async () => {
      const target = creating.current ? await creating.current : virtual ? undefined : p;
      // Only what you changed (#69a): a label or URL changed elsewhere that you didn't touch survives Save.
      const mine = new Set(rd.base ? editedOf(rd.base) : ["label", "base_url"]);
      return target
        ? api.updateProvider(target.id, { ...(key.trim() ? { api_key: key.trim() } : {}), ...(custom && mine.has("label") ? { label: label.trim() } : {}), ...(custom && mine.has("base_url") ? { base_url: baseUrl.trim() } : {}) })
        : api.addProvider({ kind: p.kind, ...(p.model ? { model: p.model } : {}), api_key: key.trim(), base_url: p.base_url ?? undefined });
    });
    if (n) {
      replace(n);
      rd.adopt(n);
      setKey("");
      setEditing(false);
      refreshAfterKey(n);
    }
  }

  async function test() {
    const t0 = performance.now();
    const n = await run("test", () => api.testProvider(p.id));
    if (n) {
      setMs(performance.now() - t0);
      setRejected(false);
      replace(n);
    }
  }

  async function setModel(m: string) {
    const n = await run("model", async () => {
      // Unsaved row: POST {kind, model} (or PATCH the one onOpen just created) so the choice persists.
      if (virtual && !creating.current) return ensure(m);
      const target = virtual ? await creating.current! : p;
      return target ? api.updateProvider(target.id, { model: m }) : undefined;
    });
    if (n) replace(n);
  }

  async function makeDefault() {
    const n = await run("default", () => api.updateProvider(p.id, { is_default: true }));
    if (n) loadProviders();
  }

  async function remove() {
    if (!confirm(`Remove ${p.label}? Its saved key is deleted.`)) return;
    const ok = await run("remove", () => api.removeProvider(p.id).then(() => true));
    if (ok) {
      setEditing(false); // W4: removed here, not elsewhere — the editor just closes
      setKey("");
      setProviders((list) => list.filter((x) => x.id !== p.id));
    }
  }

  async function clearKey() {
    const n = await run("save", () => api.updateProvider(p.id, { api_key: "" }));
    if (n) {
      replace(n);
      setEditing(false);
      refreshAfterKey(n);
    }
  }

  return (
    <li className={editing ? "editing" : undefined}>
      <div className="prow">
        <div className="pname">
          <span className="pic" aria-hidden="true">{initials(p)}</span>
          <div>
            <b>{p.label}{tag && <span className="tag">{tag}</span>}</b>
            <small>{kindLabel(p.kind)}</small>
          </div>
        </div>
        {p.has_key ? (
          <span className="kst on"><span className="dot" />key saved <code>{p.key_hint ?? "••••"}</code></span>
        ) : (
          <span className="kst off"><span className="dot" />no key</span>
        )}
        <div className="pmodel">
          {/* Always the picker (owner bug fix); an unsaved row is created by the first pick (POST {kind, model}). */}
          <ModelPicker p={p} onCommit={setModel} disabled={busy === "model"} />
          {p.base_url && <span className="bu" title={p.base_url}>{p.base_url}</span>}
        </div>
        <label className="radio" title="This provider writes meeting documents">
          <input type="radio" name="defprov" checked={p.is_default && usable(p)} disabled={!usable(p) || virtual || busy === "default"} onChange={makeDefault} />
          <span>For docs</span>
        </label>
        <div className="ptest">
          <button type="button" className="btn sm" disabled={!p.has_key || virtual || busy === "test"} onClick={test}>
            {busy === "test" && <span className="spin" aria-hidden="true" />}Test
          </button>
          <span aria-live="polite"><TestResult p={p} ms={ms} rejected={rejected} /></span>
        </div>
        <div className="pacts">
          <button type="button" className="btn sm ghost" aria-pressed={editing} aria-expanded={editing} onClick={() => { setEditing((e) => !e); setErr(null); }} style={editing ? { color: "var(--primary)" } : undefined}>
            {p.has_key ? "Edit" : "Add key"}
          </button>
          {!virtual && <button type="button" className="btn sm ghost danger" disabled={busy === "remove"} onClick={remove}>Remove</button>}
        </div>
      </div>
      <ChangedElsewhere
        show={editing && (rd.removed || rd.changed.length > 0)}
          changed={rd.changed}
          overlap={rd.overlap}
          removed={rd.removed}
          removedText={`${p.label} was removed, so its key can't be saved.`}
          onReload={() => {
            rd.reload();
            setErr(null);
            setNote(RELOADED_TEXT);
          }}
          onClose={() => {
            setEditing(false);
            setKey("");
            setErr(null);
          }}
          what={p.label}
          noun="fields"
          thing="provider"
        />
      {editing && (
        <div className="pedit">
          {custom && !virtual && (
            <>
              <label className="field narrow"><span className="sr">Label</span><input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Label" /></label>
              <label className="field"><span className="sr">Base URL</span><input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://host/v1" spellCheck={false} /></label>
            </>
          )}
          <span className="lab">{p.has_key ? "New key" : "API key"}</span>
          <KeyField id={`${uid}-key`} label={`${p.label} API key`} value={key} onChange={(v) => { setKey(v); setNote(null); }} autoFocus kind={p.kind} baseUrl={custom ? baseUrl : undefined} providerId={custom && !virtual && baseUrl.trim() === (p.base_url ?? "") ? p.id : undefined} />
          {rd.removed && editing ? (
            <button type="button" className="btn sm" disabled>Save</button>
          ) : (
            <SaveButton
              dirty={!!key.trim() || (custom && !virtual && (label.trim() !== (rd.base ?? p).label || baseUrl.trim() !== ((rd.base ?? p).base_url ?? "")))}
              busy={busy === "save"}
              invalid={keyFormat(p.kind, key).state === "bad"}
              cleanLabel={p.has_key ? "✓ Saved" : "Save"}
              onClick={saveKey}
            />
          )}
          <button type="button" className="btn sm" onClick={() => { setEditing(false); setKey(""); setErr(null); }}>Cancel</button>
          {p.has_key && !virtual && <button type="button" className="btn sm ghost danger" onClick={clearKey}>Clear key</button>}
        </div>
      )}
      {err && <div className="perr" role="alert">{err}</div>}
      {editing && note && !err && <div className="wtest" role="status">{note}</div>}
    </li>
  );
}

function AddCustom({ onDone }: { onDone: () => void }) {
  const uid = useId();
  const [f, setF] = useState({ label: "", base_url: "", model: "", key: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);
  async function save() {
    if (!f.label.trim()) return setErr("Give it a label.");
    if (!/^https?:\/\/\S+$/.test(f.base_url.trim())) return setErr("Base URL must start with http:// or https://");
    if (!f.model.trim()) return setErr("Enter a model id.");
    setBusy(true);
    setErr(null);
    try {
      const n = await api.addProvider({ kind: "openai_compatible", label: f.label.trim(), base_url: f.base_url.trim(), model: f.model.trim(), api_key: f.key.trim() });
      setProviders((l) => [...l, n]);
      onDone();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const upd = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <li className="editing">
      <form className="pcustom" onSubmit={(e) => { e.preventDefault(); save(); }} aria-label="Add custom OpenAI-compatible provider">
        <label className="pf"><span>Label</span><span className="field"><input ref={first} value={f.label} onChange={upd("label")} placeholder="e.g. LM Studio" /></span></label>
        <label className="pf"><span>Base URL</span><span className="field"><input value={f.base_url} onChange={upd("base_url")} placeholder="http://host.docker.internal:1234/v1" spellCheck={false} /></span></label>
        <label className="pf"><span>Model</span><span className="field"><input value={f.model} onChange={upd("model")} placeholder="model id" spellCheck={false} /></span></label>
        <div className="pf"><label htmlFor={`${uid}-ck`}>API key</label><KeyField id={`${uid}-ck`} label="Custom provider API key" value={f.key} onChange={(v) => setF((x) => ({ ...x, key: v }))} kind="openai_compatible" baseUrl={f.base_url} /></div>
        <div className="pbtns">
          <SaveButton type="submit" dirty={!!(f.label.trim() || f.base_url.trim() || f.model.trim() || f.key.trim())} busy={busy} invalid={keyFormat("openai_compatible", f.key).state === "bad"} cleanLabel="Save" />
          <button type="button" className="btn sm" onClick={onDone}>Cancel</button>
        </div>
        {err && <div className="perr" role="alert" style={{ gridColumn: "1 / -1", padding: 0 }}>{err}</div>}
      </form>
    </li>
  );
}

/** System page › "Cloud AI providers" (design change 10; #81-2). */
export function ProvidersCard() {
  const providers = useStore((s) => s.providers);
  const error = useStore((s) => s.providersError);
  const [adding, setAdding] = useState(false);
  const list = providers ?? [];
  const rows: Row[] = [
    ...BUILTIN.flatMap((k) => {
      const saved = list.filter((p) => p.kind === k);
      // The first row of each built-in kind keeps its key when an unsaved row becomes saved (picker stays open).
      return saved.length ? saved.map((p, i) => ({ p, virtual: false, key: i ? p.id : `kind:${k}` })) : [{ p: virtualProvider(k), virtual: true, key: `kind:${k}` }];
    }),
    ...list.filter((p) => !BUILTIN.includes(p.kind)).map((p) => ({ p, virtual: false, key: p.id })),
  ];
  return (
    <section className="card" aria-labelledby="h-doc" id="providers" style={{ gridColumn: "1 / -1" }}>
      <div className="ch">
        <h2 id="h-doc">Cloud AI providers</h2>
        <span className="note left">API keys for Claude, OpenAI and others · used by the Text model (Cloud) and Generate documents</span>
      </div>
      {/* #71-11: the one error strip (Try again re-reads) / skeleton pattern. */}
      {error && !providers ? (
        <SysError onRetry={() => void loadProviders()}>Couldn't load providers: {error}</SysError>
      ) : !providers ? (
        <SkeletonRows rows={3} label="Loading providers…" />
      ) : (
        <ul className="prov">
          {rows.map((r) => <ProviderRow key={r.key} row={r} />)}
          {adding ? (
            <AddCustom onDone={() => setAdding(false)} />
          ) : (
            <li className="padd">
              <AddButton onClick={() => setAdding(true)}>Add custom (OpenAI-compatible)</AddButton>
            </li>
          )}
        </ul>
      )}
      <div className="foot">Keys are stored in the app's local volume, never shown again in full. Text goes to a provider only when you press Generate documents, or when the Text model is set to Cloud.</div>
    </section>
  );
}
