import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useStore } from "../api/store";
import type { Provider, Settings, TextModelPatch, TextModelPick as Pick, TextModelProbe, TextModelSource } from "../api/types";
import { fmtCtx, fmtGB } from "../lib/format";
import { usable } from "../lib/providers";
import { useHostPlatform } from "../lib/platform";
import { cloudProvider, normaliseProbe, normaliseState, SOURCE_IDS, SOURCE_LABEL, type TextModelFull } from "../lib/textmodel";
import type { BuiltinModelRow, BuiltinState } from "../lib/vram";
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

/**
 * Does this **row** hold the current pick? Same as `same`, with one backend rule added (W1): a cloud pick saved
 * as "First saved provider" carries no `provider_id`, yet the backend runs it on `cloudProvider(providers, null)`
 * (the `is_default` provider). That row's own id must still count as current, or no row got the ✓ and Enter
 * started with whichever provider happened to be first in the list.
 */
function holds(row: PickValue, pick: PickValue | null, providers: Provider[] | null): boolean {
  if (!pick) return false;
  if (pick.source === "cloud" && !pick.provider_id) {
    if (row.source !== "cloud") return false;
    const def = cloudProvider(providers, null);
    // No provider list to resolve against: the same model id is all there is to compare.
    return def ? row.provider_id === def.id : row.model === pick.model;
  }
  return same(row, pick);
}

/**
 * S1 (review, C1): **the** saved Text model as a picker value — shared by the job page (`useCleanup`) and the
 * pair page, so the two can never drift again. The Built-in's saved value is its **card key** (`builtin.model`),
 * never the shared `model` id (`text_model_name` still holds the last LM Studio/Ollama model, W4), and a
 * `provider_id` belongs to the **cloud** source only: a stale one kept with a local saved source made every row
 * fail `same()` — no ✓, and Enter silently switched the run to the first LM Studio row.
 */
export function savedPick(settings: Settings | null | undefined, builtin: BuiltinState | null | undefined): PickValue | null {
  const src = settings?.text_model_source;
  if (!src) return null;
  const model = src === "builtin" ? builtin?.model ?? "" : settings?.text_model_name ?? "";
  return { source: src, model, provider_id: src === "cloud" ? settings?.text_model_provider_id ?? null : null };
}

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
  pick: PickValue | null,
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
          meta: fmtCtx(m.context_tokens) || null,
          badge: pick?.source === id && pick.model === m.id ? "suggested" : undefined,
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
  label,
  disabled,
  onPick,
  openSignal = 0,
}: {
  /**
   * The pick the next run uses — the value rows are matched against (the Built-in's **card key**, `"3b"`).
   * `null` when nothing is saved yet: the trigger then reads the neutral `Text model · choose…` (D2/QA).
   */
  value: PickValue | null;
  /**
   * What the trigger prints in place of the pick's own model — the Built-in's row label
   * (`qwen2.5-3b-instruct`) rather than its key (QA D1: the display name and the pick value are two things).
   */
  label?: string;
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
  /**
   * The highlighted row. `null` = follow the **current** pick (the ✓ row), so Enter keeps it; an arrow key
   * pins an index. It is derived on every render rather than stored as a synced index: the local probes land
   * a moment after the saved state, and a stored index used to point at whichever row took that slot after the
   * list grew — Enter then picked a different source than the ✓ (QA D1).
   */
  const [act, setAct] = useState<number | null>(null);
  const [makeDefault, setMakeDefault] = useState(false);
  const [state, setState] = useState<TextModelFull | null>(null);
  const [probes, setProbes] = useState<Partial<Record<TextModelSource, TextModelProbe | null>>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wrap = useRef<HTMLSpanElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const pop = useRef<HTMLDivElement>(null);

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

  const close = useCallback(() => {
    setOpen(false);
    setQ("");
    setMakeDefault(false);
    setAct(null);
    // Every close path — Escape, a pick, the backdrop, a click elsewhere — hands the trigger back
    // (QA D3: focus used to be dropped on BODY by the outside-click path). A disabled trigger cannot take
    // focus, so a popover that closes while a run owns it leaves focus alone (W2).
    const b = btn.current;
    if (b && !b.disabled) b.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    // W2: `Choose a model` (the notes / failed states) must not open a picker the run has disabled — the
    // trigger showed "this run's model" and could not be changed, yet the popover opened over it.
    if (openSignal > 0 && !disabled) setOpen(true);
  }, [openSignal, disabled]);

  useEffect(() => {
    if (!open) return;
    if (!state) void load();
    setAct(null); // a fresh open follows the current pick again (A7), never the last arrow position
    input.current?.focus({ preventScroll: true });
    const out = (e: MouseEvent) => {
      if (wrap.current?.contains(e.target as Node)) return;
      close();
      // The browser gives focus to whatever was clicked right after `mousedown`; a click on plain text or
      // the background would leave it on BODY, so the trigger takes it back (a real button keeps its own).
      window.setTimeout(() => {
        const a = document.activeElement;
        if (!a || a === document.body) btn.current?.focus({ preventScroll: true });
      }, 0);
    };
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
  /** Where the current pick sits in the list right now (`-1` when the search hides it). */
  const current = picks.findIndex((r) => holds({ source: r.source, model: r.model, provider_id: r.provider_id }, value, providers));
  const active = Math.min(act ?? Math.max(0, current), Math.max(0, n - 1));

  useEffect(() => {
    const el = list.current?.querySelector<HTMLElement>(`#${CSS.escape(`${uid}-o${active}`)}`);
    el?.scrollIntoView?.({ block: "nearest" });
  }, [active, uid]);

  const choose = (p: PickValue) => {
    onPick(p, makeDefault);
    close();
  };

  /**
   * QA D3: Escape closes from **anywhere** in the popover, and Tab stays inside it. The handler lives on the
   * popover, so it fires while the search field, the `Make it my default` tick, the Refresh button or the
   * Close button holds focus — the input no longer owns the keys.
   */
  const stops = () => {
    // `a[href]`, never `[href]`: SVG `<use href>` matches the latter and cannot take focus, which made Tab
    // look stuck on one control in a real browser (found in the QA D3 browser check).
    const nodes = [...(pop.current?.querySelectorAll<HTMLElement>('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])') ?? [])].filter(
      (el) => !(el as HTMLButtonElement).disabled,
    );
    // jsdom has no layout, so every element reports no box: there, keep the DOM order as written. In a real
    // browser this drops the desktop-hidden sheet Close button from the cycle.
    const laid = nodes.filter((el) => el.getClientRects().length > 0);
    return laid.length ? laid : nodes;
  };

  const onKey = (e: React.KeyboardEvent) => {
    // QA D3: Escape closes from anywhere in the popover — the search field, the tick, Refresh or Close.
    if (e.key === "Escape") {
      e.preventDefault();
      close();
      return;
    }
    if (e.key === "Tab") {
      // A trap, not a close: Tab wraps inside the popover so focus never wanders into the toolbar behind it.
      e.preventDefault();
      const list_ = stops();
      if (!list_.length) return;
      const i = list_.indexOf(document.activeElement as HTMLElement);
      const next = e.shiftKey ? (i <= 0 ? list_.length - 1 : i - 1) : i === -1 || i === list_.length - 1 ? 0 : i + 1;
      list_[next]?.focus();
      return;
    }
    // The rest of the shortcuts belong to the search field; Enter on the tick or on Refresh must do the
    // button's own job, never pick the active row.
    if ((e.target as HTMLElement | null)?.getAttribute("role") !== "combobox") return;
    if (e.key === "ArrowDown") setAct((a) => ((a ?? Math.max(0, current)) + 1) % Math.max(n, 1));
    else if (e.key === "ArrowUp") setAct((a) => ((a ?? Math.max(0, current)) - 1 + Math.max(n, 1)) % Math.max(n, 1));
    else if (e.key === "Enter" && picks[active]) choose({ source: picks[active].source, model: picks[active].model, provider_id: picks[active].provider_id });
    else return;
    e.preventDefault();
  };

  const trigger = pickLabel(value);
  /** QA D1/D2: the name on the trigger is the display label, never the value used to match rows. */
  const name = label || value?.model || "";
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
        aria-label={`Text model for the clean-up: ${name || "none"}, ${trigger.src}`}
        disabled={disabled}
        onClick={() => (open ? close() : setOpen(true))}
      >
        <span className="src">{trigger.src}</span>
        <span className="sep" aria-hidden="true">·</span>
        <span className="nm">{name || "choose…"}</span>
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && (
        <>
          <div className="pkback on" onMouseDown={() => close()} aria-hidden="true" />
          <div ref={pop} className="pkpop cpop" role="dialog" aria-modal="true" aria-label="Text model for this clean-up" onKeyDown={onKey}>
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
                aria-activedescendant={picks[active] ? `${uid}-o${active}` : undefined}
                aria-label="Search models"
                placeholder="Search models…"
                value={q}
                spellCheck={false}
                onChange={(e) => {
                  setQ(e.target.value);
                  setAct(null);
                }}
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
                  const selected = holds({ source: r.source, model: r.model, provider_id: r.provider_id }, value, providers);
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
                      className={idx === active ? "act" : undefined}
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
