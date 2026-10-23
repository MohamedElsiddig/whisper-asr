import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../api/client";
import type { Provider, ProviderModel, ProviderModels } from "../api/types";

/** Plain id list (workers' GET {url}/models) → picker rows. */
export const idsToModels = (ids: string[]): ProviderModel[] => ids.map((id) => ({ id, display_name: id, context_tokens: null, recommended: false }));
import { fmtCtx, relTime } from "../lib/format";
import { Icon } from "./Icons";

// Per-provider model lists, shared so a key save in the row can refresh what the picker shows.
const cache = new Map<string, ProviderModels>();
const errs = new Map<string, { msg: string; status: number }>();
const subs = new Set<() => void>();
const notify = () => subs.forEach((f) => f());

/** OpenCode lists are public and Claude has a built-in list; OpenAI and custom endpoints need a saved key. */
export function canLoadModels(p: Pick<Provider, "kind" | "has_key">): boolean {
  return p.kind === "opencode_zen" || p.kind === "opencode_go" || p.kind === "anthropic" || p.has_key;
}

/** Fetch (refresh=1 after a key change) and publish to every picker for this provider. */
export async function fetchProviderModels(id: string, refresh = false): Promise<{ ok: boolean; status: number }> {
  try {
    const d = await api.providerModels(id, refresh);
    cache.set(id, d);
    errs.delete(id);
    notify();
    return { ok: true, status: 200 };
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 0;
    errs.set(id, { msg: e instanceof Error ? e.message : String(e), status });
    notify();
    return { ok: false, status };
  }
}
export function clearProviderModels(id: string) {
  cache.delete(id);
  errs.delete(id);
  notify();
}

function useModels(p: Provider, enabled: boolean) {
  const [, bump] = useState(0);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    const f = () => bump((x) => x + 1);
    subs.add(f);
    return () => {
      subs.delete(f);
    };
  }, []);
  const load = useCallback(
    async (refresh = false) => {
      setLoading(true);
      await fetchProviderModels(p.id, refresh);
      setLoading(false);
    },
    [p.id],
  );
  // Owner fix 2026-10-22: never on page load (that called OpenCode with the owner's key). The list loads when the
  // picker opens, or after a key save (fetchProviderModels from the row). The closed field shows the saved id.
  const loadIfNeeded = useCallback(() => {
    if (enabled && !cache.has(p.id) && !loading) load();
  }, [enabled, p.id, loading, load]);
  const err = errs.get(p.id) ?? null;
  return { data: cache.get(p.id) ?? null, loading, err, load, loadIfNeeded };
}

function highlight(text: string, q: string): ReactNode {
  if (!q) return text;
  const i = text.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return text;
  return (
    <>
      {text.slice(0, i)}
      <mark>{text.slice(i, i + q.length)}</mark>
      {text.slice(i + q.length)}
    </>
  );
}

export function filterModels(models: ProviderModel[], q: string): ProviderModel[] {
  const s = q.trim().toLowerCase();
  if (!s) return models;
  return models.filter((m) => `${m.id} ${m.display_name}`.toLowerCase().includes(s));
}

const meta = (m: ProviderModel) => [fmtCtx(m.context_tokens), m.price].filter(Boolean).join(" · ");

/** Footer text by where the list came from (owner clarification on keys → models). */
export function modelsFooter(p: Pick<Provider, "kind" | "has_key">, d: ProviderModels): string {
  const n = d.models.length;
  const count = `${n} ${n === 1 ? "model" : "models"}`;
  if (d.source === "builtin") return `${count} · built-in list · add a key to refresh`;
  if (!p.has_key && (p.kind === "opencode_zen" || p.kind === "opencode_go")) return `${count} · public list · add a key to see your models`;
  if (d.source === "live") return `${count} available to this key · refreshed ${relTime(d.fetched_at)}`;
  return `${count} · refreshed ${relTime(d.fetched_at)} · cached`;
}

/**
 * Every provider row uses this, saved or not, keyed or not. Unsaved built-in rows use the id "new:<kind>",
 * which GET /api/providers/{id}/models accepts; the row creates the provider when a model is picked.
 */
export function ModelPicker({ p, onCommit, disabled }: { p: Provider; onCommit: (model: string) => void; disabled?: boolean }) {
  const allowed = canLoadModels(p);
  const { data, loading, err, load, loadIfNeeded } = useModels(p, allowed);
  const rejected = !!err && err.status === 409 && p.has_key;
  const needsKey = !!err && err.status === 409 && !p.has_key;
  const error = !err ? null : rejected ? "key rejected — check the key" : `couldn't load models — ${err.msg}`;
  const unavailable = !!data && data.source === "live" && p.has_key && !!p.model && !data.models.some((m) => m.id === p.model);
  return (
    <ModelCombo
      label={p.label}
      value={p.model}
      data={data}
      loading={loading}
      error={error}
      onRefresh={() => load(true)}
      onCommit={onCommit}
      disabled={disabled}
      lockedText={!allowed || (needsKey && !data) ? "add a key to load models" : undefined}
      footer={data ? modelsFooter(p, data) : undefined}
      onOpen={loadIfNeeded}
      pending={allowed && !data && !err}
      unavailable={unavailable}
    />
  );
}

export interface ComboData {
  models: ProviderModel[];
  fetched_at?: string;
  source?: "live" | "cache" | "builtin";
}

/** Searchable model combobox (10a); providers and workers both use it. */
export function ModelCombo({
  label,
  value,
  data,
  loading,
  error,
  onRefresh,
  onCommit,
  disabled,
  lockedText,
  onOpen,
  pending,
  footer,
  unavailable,
}: {
  label: string;
  value: string;
  data: ComboData | null;
  loading: boolean;
  error: string | null;
  onRefresh?: () => void;
  onCommit: (model: string) => void;
  disabled?: boolean;
  /** Renders the field disabled with this placeholder (e.g. "add a key to load models"). */
  lockedText?: string;
  onOpen?: () => void;
  /** List not requested yet (unsaved row): show the loading state while onOpen saves it. */
  pending?: boolean;
  footer?: string;
  /** The saved choice isn't in the key's list: keep it, flag it, nudge to pick another. */
  unavailable?: boolean;
}) {
  const uid = useId();
  const p = { label, model: value };
  loading = loading || (!!pending && !data);
  const load = () => onRefresh?.();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [act, setAct] = useState(0);
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);

  const models = data?.models ?? [];
  const rows = useMemo(() => filterModels(models, q), [models, q]);
  // Custom-id fallback only once the list has loaded (or failed): while loading, Enter must not save the half-typed query.
  const custom = !loading && q.trim() && !rows.some((m) => m.id === q.trim()) && rows.length === 0 ? q.trim() : null;
  const current = models.find((m) => m.id === p.model);
  const n = custom ? 1 : rows.length;

  const close = useCallback((focus = true) => {
    setOpen(false);
    setQ("");
    if (focus) btn.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    input.current?.focus({ preventScroll: true });
    const i = rows.findIndex((m) => m.id === p.model);
    setAct(Math.max(0, i));
    const out = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && close(false);
    document.addEventListener("mousedown", out);
    return () => document.removeEventListener("mousedown", out);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Keep the active option scrolled into the list.
  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLElement>(`#${CSS.escape(`${uid}-o${act}`)}`);
    el?.scrollIntoView?.({ block: "nearest" });
  }, [act, uid]);

  const choose = (id: string) => {
    if (id && id !== p.model) onCommit(id);
    close();
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") setAct((a) => (a + 1) % Math.max(n, 1));
    else if (e.key === "ArrowUp") setAct((a) => (a - 1 + Math.max(n, 1)) % Math.max(n, 1));
    else if (e.key === "Enter") {
      if (custom) choose(custom);
      else if (rows[act]) choose(rows[act].id);
    } else if (e.key === "Escape") close();
    else if (e.key === "Tab") close(false);
    else return;
    e.preventDefault();
  };

  if (lockedText)
    return (
      <button type="button" className="pkf" disabled aria-label={`${p.label} model`}>
        <span className="pid ph">{lockedText}</span>
        <Chevron />
      </button>
    );

  const listId = `${uid}-list`;
  return (
    <div className="pkwrap" ref={wrap}>
      <button
        ref={btn}
        type="button"
        className="pkf"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`${p.label} model${p.model ? `: ${p.model}` : ""}`}
        disabled={disabled}
        onClick={() => {
          if (open) return close();
          onOpen?.();
          setOpen(true);
        }}
      >
        {p.model ? <span className="pid">{p.model}</span> : <span className="pid ph">choose a model…</span>}
        {p.model && (unavailable ? <span className="pnm warn">· not available to this key</span> : data && <span className="pnm">· {current?.display_name ?? "custom id"}</span>)}
        <Chevron />
      </button>
      {open && (
        <>
          <div className="pkback on" onMouseDown={() => close(false)} aria-hidden="true" />
          <div className="pkpop" role="dialog" aria-label={`${p.label} models`}>
            <div className="sh">
              <b>{p.label} · choose model</b>
              <button type="button" className="iconbtn" aria-label="Close" onClick={() => close()}><Icon name="x" /></button>
            </div>
            <div className="pks">
              <Icon name="search" />
              <input
                ref={input}
                type="text"
                role="combobox"
                aria-expanded="true"
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={n ? `${uid}-o${act}` : undefined}
                aria-label={`Search ${p.label} models`}
                placeholder="Search models…"
                value={q}
                spellCheck={false}
                onChange={(e) => {
                  setQ(e.target.value);
                  setAct(0);
                }}
                onKeyDown={onKey}
              />
              <kbd>↑↓ Enter Esc</kbd>
            </div>
            <ul className="pkl" id={listId} role="listbox" ref={listRef} aria-label={`${p.label} models`} aria-busy={loading && !data}>
              {loading && !data ? (
                Array.from({ length: 5 }, (_, i) => <li key={i} className="skel" aria-hidden="true" />)
              ) : error && !data ? (
                <>
                  <li className="pkerr" role="alert">
                    ✗ {error}
                    {onRefresh && <button type="button" className="btn sm" onClick={load}>↻ Retry</button>}
                  </li>
                  {custom && <CustomRow id={`${uid}-o0`} q={custom} act onPick={() => choose(custom)} />}
                </>
              ) : null}
              {unavailable && !q && data && (
                <li className="none warnrow" role="presentation">
                  <code>{p.model}</code> isn't available to this key. Pick another model below.
                </li>
              )}
              {loading && !data ? null : error && !data ? null : custom ? (
                <CustomRow id={`${uid}-o0`} q={custom} act={act === 0} onPick={() => choose(custom)} />
              ) : rows.length === 0 ? (
                <li className="none" role="presentation">No models listed. Type a model id.</li>
              ) : (
                rows.map((m, i) => {
                  const sel = m.id === p.model;
                  return (
                    <li
                      key={m.id}
                      id={`${uid}-o${i}`}
                      role="option"
                      aria-selected={sel}
                      className={i === act ? "act" : undefined}
                      onMouseEnter={() => setAct(i)}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => choose(m.id)}
                    >
                      <span className="ck" aria-hidden="true">{sel ? "✓" : ""}</span>
                      <span className="t">
                        <b>
                          <span>{highlight(m.id, q.trim())}</span>
                          {m.recommended && <i className="recbadge">recommended</i>}
                          {m.loaded && <i className="recbadge">Loaded</i>}
                        </b>
                        {m.display_name && m.display_name !== m.id && <small>{highlight(m.display_name, q.trim())}</small>}
                      </span>
                      <span className="m">{meta(m)}</span>
                    </li>
                  );
                })
              )}
            </ul>
            <div className="pkft">
              {loading && !data ? (
                <span>loading models…</span>
              ) : error && !data ? (
                <span>last refresh failed</span>
              ) : (
                <span>
                  {footer ?? (
                    <>
                      {models.length} {models.length === 1 ? "model" : "models"}
                      {data?.fetched_at ? ` · refreshed ${relTime(data.fetched_at)}` : ""}
                    </>
                  )}
                  {error ? (error.startsWith("key rejected") ? " · key rejected" : " · refresh failed") : ""}
                </span>
              )}
              {onRefresh && <button type="button" onClick={load} disabled={loading}>{loading && data ? "Refreshing…" : "↻ Refresh"}</button>}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function CustomRow({ id, q, act, onPick }: { id: string; q: string; act: boolean; onPick: () => void }) {
  return (
    <li id={id} role="option" aria-selected="false" className={`none${act ? " act" : ""}`} onMouseDown={(e) => e.preventDefault()} onClick={onPick}>
      No match — use '<code>{q}</code>' as a custom id<kbd>Enter</kbd>
    </li>
  );
}

function Chevron() {
  return (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true">
      <path d="m6 9 6 6 6-6" />
    </svg>
  );
}
