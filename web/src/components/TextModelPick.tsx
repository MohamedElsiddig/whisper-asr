import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useStore } from "../api/store";
import type { Provider, TextModelPatch, TextModelPick as Pick, TextModelProbe, TextModelSource } from "../api/types";
import { fmtCtx, fmtGB } from "../lib/format";
import { usable } from "../lib/providers";
import { useHostPlatform } from "../lib/platform";
import { normaliseProbe, normaliseState, SOURCE_IDS, SOURCE_LABEL, type TextModelFull } from "../lib/textmodel";
import type { BuiltinModelRow } from "../lib/vram";
import { Icon } from "./Icons";

/**
 * Change 46c (approved): **the text model for one clean-up**, chosen in the pair page's header.
 *
 * It is the same text-model choice the Wording card writes (the four sources, detection on demand), but the
 * pick here is **per run**: it goes only in the start body. `Make it my default` is the one act that writes the
 * global setting (`PUT /api/textmodel`), and it starts off (A7 — the picker also always opens on the saved
 * Text model, never on the previous run's override).
 *
 * Detection is on demand: the state is read when the picker opens (never on page load), and the two local
 * sources are probed then too. Nothing here calls a model: only Save/Refresh do, and neither is a paid call.
 */

export interface PickValue {
  source: TextModelSource;
  model: string;
  provider_id?: string | null;
}

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Row =
  | { kind: "group"; key: string; source: TextModelSource; state: string | null }
  | { kind: "note"; key: string; text: string }
  | {
      kind: "model";
      key: string;
      source: TextModelSource;
      model: string;
      label: string;
      sub: string | null;
      meta: string | null;
      provider_id?: string | null;
      badge?: string;
      disabled?: boolean;
    };

const same = (p: PickValue, q: PickValue | null) =>
  !!q && p.source === q.source && p.model === q.model && (p.provider_id ?? null) === (q.provider_id ?? null);

/** `Built-in · Qwen3.5-2B` — the trigger's own label (source + model). */
export const pickLabel = (p: PickValue | null): { src: string; model: string } => ({
  src: p ? SOURCE_LABEL[p.source] : "Text model",
  model: p?.model ?? "",
});

function builtinRows(state: TextModelFull | null): Row[] {
  const b = state?.builtin;
  const rows: Row[] = [];
  const models: BuiltinModelRow[] = b?.models ?? [];
  for (const m of models) {
    const sub = m.installed ? `on this machine${m.sizeBytes ? ` · ${fmtGB(m.sizeBytes)}` : ""}` : "not downloaded";
    const disabled = m.allowed === false || !m.installed;
    rows.push({
      kind: "model",
      key: `builtin:${m.key}`,
      source: "builtin",
      model: m.key,
      label: m.label,
      sub: disabled && m.allowed === false ? (m.disabledReason ?? sub) : sub,
      meta: m.peakMb ? `${fmtGB(m.peakMb)}` : m.sizeBytes ? fmtGB(m.sizeBytes) : null,
      badge: state?.builtin?.model === m.key ? "suggested" : undefined,
      disabled,
    });
  }
  if (!models.length && b?.model) {
    rows.push({
      kind: "model",
      key: `builtin:${b.model}`,
      source: "builtin",
      model: b.model,
      label: b.model,
      sub: b.loaded ? "on this machine" : null,
      meta: null,
      disabled: false,
    });
  }
  return rows;
}

function cloudRows(providers: Provider[] | null): Row[] {
  const list = (providers ?? []).filter(usable);
  return list.map((p) => ({
    kind: "model",
    key: `cloud:${p.id}`,
    source: "cloud",
    model: p.model,
    provider_id: p.id,
    label: p.label,
    sub: p.has_key ? "key saved" : "add a key in System → Providers",
    meta: "leaves this machine",
    disabled: !p.model,
  }));
}

function sourceRows(
  id: TextModelSource,
  state: TextModelFull | null,
  probes: Partial<Record<TextModelSource, TextModelProbe | null>>,
  providers: Provider[] | null,
  pick: PickValue,
  label: string,
  probing: boolean,
): Row[] {
  const info = state?.sources.find((s) => s.id === id) ?? null;
  const rows: Row[] = [];
  if (id === "lmstudio" || id === "ollama") {
    const probe = probes[id] ?? null;
    const running = !!probe?.available || !!probe?.running;
    if (probe === null && probing) {
      rows.push({ kind: "group", key: `g:${id}`, source: id, state: "checking…" });
      return rows;
    }
    rows.push({ kind: "group", key: `g:${id}`, source: id, state: info && !info.available ? info.reason ?? "not available" : running ? null : "not running" });
    if (!running) {
      rows.push({ kind: "note", key: `n:${id}`, text: `Start ${label}, then ↻ Refresh` });
    } else {
      for (const m of probe?.models ?? []) {
        rows.push({
          kind: "model",
          key: `${id}:${m.id}`,
          source: id,
          model: m.id,
          label: m.name && m.name !== m.id ? m.name : m.id,
          sub: m.name && m.name !== m.id ? m.id : null,
          meta: fmtCtx(m.context_tokens) || null,          badge: pick.source === id && pick.model === m.id ? "suggested" : undefined,
        });
      }
      if (!probe?.models.length)
        rows.push({ kind: "note", key: `n:${id}`, text: `No models answered at ${state?.base_url ?? label}. Press ↻ Refresh.` });
    }
    return rows;
  }
  if (id === "builtin") {
    const b = state?.builtin ?? null;
    const why = !info || info.available === false ? info?.reason ?? null : b?.reason ?? null;
    rows.push({ kind: "group", key: `g:${id}`, source: id, state: why ?? "on this card" });
    if (b?.available === false && why) rows.push({ kind: "note", key: `n:${id}`, text: why });
    else rows.push(...builtinRows(state));
    return rows;
  }
  rows.push({ kind: "group", key: `g:${id}`, source: id, state: "asks before every clean-up" });
  const cloud = cloudRows(providers);
  if (!cloud.length) rows.push({ kind: "note", key: `n:${id}`, text: "No provider has a key yet. Add one in System → Providers." });
  else rows.push(...cloud);
  return rows;
}

export function TextModelPickButton({
  value,
  disabled,
  onPick,
  openSignal = 0,
}: {
  /** What the next run will use (the saved model until the owner changes it here). */
  value: PickValue;
  /** A run is in flight: the trigger names that run's model and cannot be changed. */
  disabled?: boolean;
  onPick: (pick: PickValue, makeDefault: boolean) => void;
  /** Change 46d: `Choose a model` (the model gone / failed states) opens the picker by bumping this. */
  openSignal?: number;
}) {
  const settings = useStore((s) => s.settings);
  const providers = useStore((s) => s.providers);
  const platform = useHostPlatform();
  const uid = useId();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [act, setAct] = useState(0);
  const [makeDefault, setMakeDefault] = useState(false);
  const [state, setState] = useState<TextModelFull | null>(null);
  const [probes, setProbes] = useState<Partial<Record<TextModelSource, TextModelProbe | null>>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wrap = useRef<HTMLSpanElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  const load = useCallback(
    async (refresh = false) => {
      setLoading(true);
      setError(null);
      try {
        const st = normaliseState(await api.textModel(), settings, platform);
        setState(st);
        const [lm, ol] = await Promise.all([
          api.textModelModels("lmstudio", refresh).then(normaliseProbe).catch(() => null),
          api.textModelModels("ollama", refresh).then(normaliseProbe).catch(() => null),
        ]);
        setProbes({ lmstudio: lm, ollama: ol });
      } catch (e) {
        setError(errText(e));
      } finally {
        setLoading(false);
      }
    },
    [settings, platform],
  );

  const close = useCallback((focus = true) => {
    setOpen(false);
    setQ("");
    setMakeDefault(false);
    if (focus) btn.current?.focus();
  }, []);

  useEffect(() => {
    if (openSignal > 0) setOpen(true);
  }, [openSignal]);

  useEffect(() => {
    if (!open) return;
    if (!state) void load();
    input.current?.focus({ preventScroll: true });
    const out = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && close(false);
    document.addEventListener("mousedown", out);
    return () => document.removeEventListener("mousedown", out);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const all = useMemo(() => {
    const rows: Row[] = [];
    for (const id of SOURCE_IDS) rows.push(...sourceRows(id, state, probes, providers, value, SOURCE_LABEL[id], loading));
    return rows;
  }, [state, probes, providers, value, loading]);

  /** Search filters by model name, hides a group with no match, and keeps one empty-source line per group. */
  const rows = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s) return all;
    // Only the groups that have a matching model, and no group without one.
    const out: Row[] = [];
    let group: Row | null = null;
    for (const r of all) {
      if (r.kind === "group") {
        group = r;
        continue;
      }
      if (r.kind !== "model") continue;
      if (`${r.label} ${r.model}`.toLowerCase().includes(s)) {
        if (group) {
          out.push(group);
          group = null;
        }
        out.push(r);
      }
    }
    return out;
  }, [all, q]);

  const picks = useMemo(() => rows.filter((r): r is Extract<Row, { kind: "model" }> => r.kind === "model" && !r.disabled), [rows]);
  const n = picks.length;

  useEffect(() => {
    if (!open) return;
    const i = picks.findIndex((r) => same({ source: r.source, model: r.model, provider_id: r.provider_id }, value));
    setAct(Math.max(0, i));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, picks.length]);

  useEffect(() => {
    const el = list.current?.querySelector<HTMLElement>(`#${CSS.escape(`${uid}-o${act}`)}`);
    el?.scrollIntoView?.({ block: "nearest" });
  }, [act, uid]);

  const choose = (p: PickValue) => {
    onPick(p, makeDefault);
    close();
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") setAct((a) => (a + 1) % Math.max(n, 1));
    else if (e.key === "ArrowUp") setAct((a) => (a - 1 + Math.max(n, 1)) % Math.max(n, 1));
    else if (e.key === "Enter" && picks[act]) choose({ source: picks[act].source, model: picks[act].model, provider_id: picks[act].provider_id });
    else if (e.key === "Escape") close();
    else if (e.key === "Tab") close(false);
    else return;
    e.preventDefault();
  };

  const label = pickLabel(value);
  let pickIndex = -1;
  const listId = `${uid}-list`;

  return (
    <span className="pkwrap" ref={wrap}>
      <button
        ref={btn}
        type="button"
        className="cpick"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-disabled={disabled || undefined}
        aria-label={`Text model for the clean-up: ${label.model || "none"}, ${label.src}`}
        disabled={disabled}
        onClick={() => (open ? close() : setOpen(true))}
      >
        <span className="src">{label.src}</span>
        <span className="sep" aria-hidden="true">·</span>
        <span className="nm">{label.model || "choose…"}</span>
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && (
        <>
          <div className="pkback on" onMouseDown={() => close(false)} aria-hidden="true" />
          <div className="pkpop" role="dialog" aria-label="Text model for this clean-up">
            <div className="sh">
              <b>Text model</b>
              <button type="button" className="iconbtn" aria-label="Close" onClick={() => close()}>
                <Icon name="x" />
              </button>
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
                aria-activedescendant={picks[act] ? `${uid}-o${act}` : undefined}
                aria-label="Search models"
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
            <ul className="pkl" id={listId} role="listbox" aria-label="Text models" ref={list} aria-busy={loading && !state}>
              {loading && !state ? (
                Array.from({ length: 4 }, (_, i) => <li key={i} className="skel" aria-hidden="true" />)
              ) : error && !state ? (
                <li className="pkerr" role="alert" title={error ?? undefined}>
                  Couldn't read the Text model setting.
                  <button type="button" className="btn sm" onClick={() => void load()}>Retry</button>
                </li>
              ) : (
                <>
                {picks.length === 0 && !loading && (
                  <li className="none" role="presentation">
                    {q.trim() ? `No model matches “${q.trim()}”.` : "No model is available for this source yet."}
                  </li>
                )}
                {rows.map((r) => {
                  if (r.kind === "group")
                    return (
                      <li key={r.key} className="grp" role="presentation">
                        {SOURCE_LABEL[r.source]}
                        {r.state && <span className="gst">{r.state}</span>}
                      </li>
                    );
                  if (r.kind === "note")
                    return (
                      <li key={r.key} className="off" aria-disabled="true">
                        <Icon name="alert" />
                        <span>{r.text}</span>
                      </li>
                    );
                  const idx = r.disabled ? -1 : ++pickIndex;
                  const selected = same({ source: r.source, model: r.model, provider_id: r.provider_id }, value);
                  if (r.disabled)
                    return (
                      <li key={r.key} className="off" aria-disabled="true">
                        <Icon name="x" />
                        <span>
                          {r.label}
                          {r.sub && <small>{r.sub}</small>}
                          {r.meta && <em>{r.meta}</em>}
                        </span>
                      </li>
                    );
                  return (
                    <li
                      key={r.key}
                      id={`${uid}-o${idx}`}
                      role="option"
                      aria-selected={selected}
                      className={idx === act ? "act" : undefined}
                      onMouseEnter={() => setAct(idx)}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => choose({ source: r.source, model: r.model, provider_id: r.provider_id })}
                    >
                      <span className="ck" aria-hidden="true">{selected ? "✓" : ""}</span>
                      <span className="t">
                        <b>
                          <span>{r.label}</span>
                          {r.badge && <i className="recbadge">{r.badge}</i>}
                        </b>
                        {r.sub && <small>{r.sub}</small>}
                      </span>
                      <span className="m">{r.meta}</span>
                    </li>
                  );
                })}
                </>
              )}
            </ul>
            <div className="pkft">
              <label className="chk">
                <input type="checkbox" checked={makeDefault} onChange={(e) => setMakeDefault(e.target.checked)} />
                Make it my default
              </label>
              <button type="button" onClick={() => void load(true)} disabled={loading}>
                {loading && state ? "Refreshing…" : "↻ Refresh"}
              </button>
            </div>
          </div>
        </>
      )}
    </span>
  );
}

/** The pick as the page sends it: only fields that differ from the saved model (a probe only for an override). */
export function overrideOf(pick: PickValue | null, saved: PickValue | null): Pick | null {
  if (!pick) return null;
  if (same(pick, saved)) return null;
  return { source: pick.source, model: pick.model, provider_id: pick.provider_id ?? null };
}

/**
 * Change 46c: `Make it my default` is the one write. The Built-in's saved model is **`builtin_model`** (its
 * card key "3b"/"7b"), not the shared `model` id — `PUT /api/textmodel` keeps the two apart, so sending the
 * key as `model` would save the source without the picked built-in model.
 */
export function defaultPatch(p: PickValue): TextModelPatch {
  if (p.source === "builtin") return { source: "builtin", builtin_model: p.model };
  return { source: p.source, model: p.model, ...(p.provider_id ? { provider_id: p.provider_id } : {}) };
}
