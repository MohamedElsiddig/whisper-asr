/**
 * P3.8 · S5 (change 37): the text model that cleans up (and translates) a transcript.
 *
 * The backend separates the two things the card needs (docs/API-CONTRACT.md → "Text model + Clean up"):
 *   GET /api/textmodel        the saved choice + whether it can work + the four sources — no request
 *   GET /api/textmodel/models one source detected on demand (a local GET, the worker's last /health,
 *                             or the provider's model list) — never called for the cloud on page load
 * This module normalises both, so the card never guesses a shape.
 */
import type { Provider, ProviderModel, Settings, TextModelProbe, TextModelResidency, TextModelSource, TextModelState, TextModelSourceInfo, TextModelTest, ThinkingLevel, ThinkingTask } from "../api/types";
import type { HostPlatform } from "./platform";
import { downloadPercent, downloadPhase, isResident, isVramShort, normaliseBuiltin, primaryModel, type BuiltinState } from "./vram";

export const SOURCE_IDS: TextModelSource[] = ["lmstudio", "ollama", "builtin", "cloud"];
export const SOURCE_LABEL: Record<TextModelSource, string> = {
  lmstudio: "LM Studio",
  ollama: "Ollama",
  builtin: "Built-in",
  cloud: "Cloud",
};
/**
 * The fallback reason for a backend that does not list the Built-in source at all (change 44 superseded
 * "Built-in runs on the Mac": the card's own memory now decides, and the worker publishes the block).
 */
export const BUILTIN_REASON =
  "This app did not receive this card's memory report, so the built-in model can't be sized.";

export type SourceDot = "ok" | "off" | "na";
export const DOT_WORD: Record<SourceDot, string> = {
  ok: "detected",
  off: "not running",
  na: "not available on this machine",
};

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const bool = (v: unknown): boolean => v === true;
const num = (v: unknown): number | null => (typeof v === "number" && isFinite(v) ? v : null);
export const isTextSource = (v: unknown): v is TextModelSource =>
  typeof v === "string" && (SOURCE_IDS as string[]).includes(v);

export const THINKING_TASKS: { id: ThinkingTask; label: string; hint: string }[] = [
  { id: "cleanup", label: "Clean up", hint: "transcripts and dictation" },
  { id: "translate", label: "Translate", hint: "text and audio" },
  { id: "edit", label: "Edit by voice", hint: "dictation edits" },
  { id: "assistant", label: "Assistant", hint: "routing and answers" },
  { id: "summaries", label: "Summaries", hint: "the assistant's summaries" },
  { id: "documents", label: "Documents", hint: "requirements and translation files" },
];
export const THINKING_LEVELS: { id: ThinkingLevel; label: string }[] = [
  { id: "auto", label: "Auto" }, { id: "off", label: "No thinking" }, { id: "low", label: "Low" }, { id: "medium", label: "Medium" }, { id: "high", label: "High" },
];

/** Every task, a missing or unknown value reading as `auto`. */
export function normaliseThinking(raw: unknown): Record<ThinkingTask, ThinkingLevel> {
  const r = isObj(raw) ? raw : {};
  const out = {} as Record<ThinkingTask, ThinkingLevel>;
  for (const t of THINKING_TASKS) out[t.id] = THINKING_LEVELS.some((l) => l.id === r[t.id]) ? (r[t.id] as ThinkingLevel) : "auto";
  return out;
}

/** `GET /api/textmodel`, with Settings (`text_model_*`) as the fallback for an older backend. */
export function normaliseState(raw: unknown, settings?: Settings | null, platform: HostPlatform = "unknown"): TextModelFull {
  const r = isObj(raw) ? raw : {};
  const source = isTextSource(r.source) ? r.source : isTextSource(settings?.text_model_source) ? settings!.text_model_source! : "lmstudio";
  const listed = Array.isArray(r.sources) ? r.sources.filter(isObj) : [];
  const byId = new Map<string, Record<string, unknown>>();
  for (const s of listed) {
    const id = str(s.id);
    if (id) byId.set(id, s);
  }
  // A backend that does not list the sources keeps the historic Mac default for the built-in.
  const macBuiltin = platform !== "linux";
  const sources: TextModelSourceInfo[] = SOURCE_IDS.map((id) => {
    const row = byId.get(id);
    const available =
      row && row.available !== undefined
        ? bool(row.available)
        : id === "lmstudio" || id === "ollama"
          ? true
          : id === "builtin"
            ? macBuiltin
            : false;
    return {
      id,
      label: str(row?.label) ?? SOURCE_LABEL[id],
      available,
      reason: str(row?.reason) ?? (id === "builtin" && !available ? BUILTIN_REASON : null),
    };
  });
  const builtin = normaliseBuiltin(r.builtin);
  return {
    source,
    base_url: str(r.base_url),
    model: str(r.model) ?? str(settings?.text_model_name) ?? "",
    provider_id: str(r.provider_id) ?? str(settings?.text_model_provider_id),
    cloud_allowed: bool(r.cloud_allowed) || bool(settings?.text_model_cloud_allowed),
    cleanup_auto: bool(r.cleanup_auto) || bool(settings?.cleanup_auto),
    // #54: the switch is one saved app setting, not a Built-in field. Two different gaps, two different answers:
    //   · absent key  — a backend older than #54, which answers it only inside `builtin`; that block is the fallback
    //     (never a guessed default), so the card keeps working against an older app;
    //   · present, not a boolean — the backend always sends the key and sends `null` when the owner never saved it.
    //     Its release condition is `saved is True`, so a run frees nothing: the tick must read **off**, not inherit
    //     the Built-in band's default (that would tick a switch whose effect never happens).
    unload_whisper: "unload_whisper" in r
      ? r.unload_whisper === true
      : (builtin?.unloadWhisper ?? builtin?.unloadDefault ?? null),
    // A64: an older backend sends none: every task reads `auto`, and support is not known
    thinking: normaliseThinking(r.thinking),
    thinking_support: r.thinking_support === "yes" || r.thinking_support === "no" ? r.thinking_support : "unknown",
    lmstudio_token_set: r.lmstudio_token_set === true,
    lmstudio_token_host: str(r.lmstudio_token_host),
    // an older backend (before W3) does not say: a saved token then applies, as it did
    lmstudio_token_applies: r.lmstudio_token_set === true && r.lmstudio_token_applies !== false,
    translate_engine: r.translate_engine === "whisper" ? "whisper" : "text",
    translate_source: r.translate_source === "lmstudio" || r.translate_source === "ollama" || r.translate_source === "cloud" ? r.translate_source : "same",
    translate_model: str(r.translate_model) ?? "",
    ready: bool(r.ready),
    reason: str(r.reason),
    sources,
    builtin,
  };
}

/** The card's state plus the Built-in block (change 44). `builtin` is null on a backend without it. */
export type TextModelFull = TextModelState & { builtin: BuiltinState | null };

export const sourceInfo = (s: TextModelState, id: TextModelSource): TextModelSourceInfo =>
  s.sources.find((x) => x.id === id) ?? { id, label: SOURCE_LABEL[id], available: false, reason: null };

/** `GET /api/textmodel/models?source=` (null when the answer is not a probe). */
export function normaliseProbe(raw: unknown): TextModelProbe | null {
  if (!isObj(raw) || !isTextSource(raw.source)) return null;
  const models = Array.isArray(raw.models)
    ? raw.models.filter(isObj).flatMap((m) => {
        const id = str(m.id);
        if (!id) return [];
        return [{ id, name: str(m.name) ?? id, context_tokens: num(m.context_tokens), loaded: typeof m.loaded === "boolean" ? m.loaded : null }];
      })
    : [];
  return {
    source: raw.source,
    available: bool(raw.available),
    running: bool(raw.running),
    models,
    detail: str(raw.detail),
    cached: bool(raw.cached),
    fetched_at: str(raw.fetched_at) ?? "",
    source_kind: str(raw.source_kind) === "worker" ? "worker" : str(raw.source_kind) === "provider" ? "provider" : "local",
    base_url: str(raw.base_url) ?? undefined,
    residency: residencyOf(raw.residency),
    ...(raw.auth === "refused" || raw.auth === "required" ? { auth: raw.auth } : {}),
    info: isObj(raw.info) ? (raw.info as TextModelProbe["info"]) : undefined,
    provider_id: str(raw.provider_id) ?? undefined,
    provider_label: str(raw.provider_label) ?? undefined,
  };
}

/**
 * #54: the server's residency API as a shape the card can read without guessing. Null when the backend sent
 * none; inside it, `null` means "the backend did not say", which is never the same as `false`.
 */
function residencyOf(raw: unknown): TextModelResidency | null {
  if (!isObj(raw)) return null;
  return {
    supported: typeof raw.supported === "boolean" ? raw.supported : null,
    loaded: typeof raw.loaded === "boolean" ? raw.loaded : null,
    model: str(raw.model),
  };
}

/**
 * The dot beside a source name. LM Studio/Ollama need their own probe; Built-in is available-in-the-app
 * plus downloaded; Cloud is "a saved provider with a key and a model" (no request).
 */
export function sourceDot(s: TextModelState & { builtin?: BuiltinState | null }, probes: Partial<Record<TextModelSource, TextModelProbe>>, id: TextModelSource): SourceDot {
  const info = sourceInfo(s, id);
  if (id === "builtin") {
    // Change 44: the card's own memory decides, not a platform check and not an extra probe.
    if (s.builtin) {
      if (s.builtin.band !== "swap" && s.builtin.band !== "room") return "na";
      return primaryModel(s.builtin)?.installed ? "ok" : "off";
    }
    if (!info.available) return "na";
    const probe = probes.builtin;
    return probe ? (probe.info?.installed ? "ok" : "off") : "off";
  }
  if (id === "cloud") return info.available && s.cloud_allowed ? "ok" : "off";
  const probe = probes[id];
  return probe?.running ? "ok" : "off";
}

export type TextPillTone = "ok" | "warn" | "neutral" | "bad";
export interface TextPill {
  text: string;
  tone: TextPillTone;
}

/** The at-a-glance answer; `tested` is the last Test for the **current** source. */
export function pillFor(
  s: TextModelState & { builtin?: BuiltinState | null },
  probes: Partial<Record<TextModelSource, TextModelProbe>>,
  tested?: TextModelTest | null,
): TextPill {
  if (tested && !tested.ok && tested.source === s.source) {
    // Change 44: a worker 507 is the card's own state, not a generic "Test failed".
    if (s.source === "builtin" && isVramShort(tested.error)) return { text: "Not enough VRAM", tone: "bad" };
    return { text: "Test failed", tone: "bad" };
  }
  if (s.source === "builtin") {
    const b = s.builtin ?? null;
    if (!b) return { text: "Not available here", tone: "neutral" };
    if (b.band === "off" || b.band === "unknown") return { text: "Not available", tone: "neutral" };
    if (isVramShort(b.error)) return { text: "Not enough VRAM", tone: "bad" };
    const m = primaryModel(b);
    if (!m) return { text: "Not downloaded", tone: "warn" };
    const phase = downloadPhase(m);
    if (phase === "downloading") {
      // Review S7: an unknown size has no percentage — say "Downloading…" rather than a fabricated 0 %.
      const pct = downloadPercent(m.download);
      return { text: pct == null ? "Downloading…" : `Downloading ${pct}%`, tone: "warn" };
    }
    if (phase === "failed") return { text: "Download failed", tone: "bad" };
    if (!m.installed) return { text: "Not downloaded", tone: "warn" };
    // Review W2: the pill speaks about **this** row. A different built-in being resident is not this one loaded.
    return isResident(m, b.loaded) ? { text: "Ready · loaded", tone: "ok" } : { text: "Ready", tone: "ok" };
  }
  if (s.source === "cloud") {
    if (!s.cloud_allowed) return { text: "Off", tone: "neutral" };
    if (!sourceInfo(s, "cloud").available) return { text: "Not set up", tone: "neutral" };
    if (!s.model) return { text: "Needs a model", tone: "warn" };
    return { text: "Ready · cloud", tone: "ok" };
  }
  const probe = probes[s.source];
  if (probe && !probe.running) return { text: "Not set up", tone: "neutral" };
  // #56n4: LM Studio is up but turned the token away — the badge goes red, in words too (never colour alone).
  if (probe?.auth === "refused") return { text: "Token refused", tone: "bad" };
  if (probe?.auth === "required") return { text: "Needs a token", tone: "bad" };
  if (!s.model) return { text: "Needs a model", tone: "warn" };
  return { text: "Ready", tone: "ok" };
}

/** `0.8 s` from the test's own seconds (already a float). */
export function secLabel(sec: number | null | undefined): string {
  if (sec == null || !isFinite(sec)) return "";
  return `${sec < 10 ? sec.toFixed(1) : Math.round(sec)} s`;
}

/** `32k context` / `128k context` / `1M context` — the card's own wording, not the app's `fmtCtx`. */
export function contextLabel(tokens: number | null | undefined): string {
  if (!tokens) return "";
  if (tokens >= 1_000_000) return `${+(tokens / 1_000_000).toFixed(1)}M context`;
  return `${Math.round(tokens / 1024)}k context`;
}

/** A probe's rows as the shared `ModelCombo` wants them. */
export function probeModels(probe: TextModelProbe | undefined): ProviderModel[] {
  return (probe?.models ?? []).map((m) => ({
    id: m.id,
    display_name: m.name,
    context_tokens: m.context_tokens,
    recommended: false,
    loaded: m.loaded === true,
  }));
}

/** The one-line meta under the model field: "32k context · 4.7 GB · loaded". */
export function modelMeta(m: ProviderModel | undefined, loaded?: string | null): string {
  if (!m) return "";
  return [contextLabel(m.context_tokens), m.price, m.loaded || m.id === loaded ? "loaded" : ""].filter(Boolean).join(" · ");
}

/** The saved provider row behind `provider_id`, if the Documents providers list has it. */
export function cloudProvider(providers: Provider[] | null | undefined, id: string | null | undefined): Provider | null {
  if (!providers) return null;
  const chosen = id ? providers.find((p) => p.id === id) : undefined;
  if (chosen) return chosen;                     // a removed provider falls back to the saved one, like the server
  const usable = providers.filter((p) => p.enabled && p.has_key && !!p.model);
  return usable.find((p) => p.is_default) ?? usable[0] ?? null;
}

/** "OpenAI · gpt-4o-mini" — the cloud confirm names both. */
export function cloudLabel(providers: Provider[] | null | undefined, providerId: string | null | undefined, model: string | null | undefined): string {
  const p = cloudProvider(providers, providerId);
  const label = p?.label ?? providerId ?? "the provider";
  return `${label} · ${model || p?.model || "the model"}`;
}

/** The laptop's LM Studio could not create `~/.lmstudio/.internal/temp`; the raw path is not a helpful lead. */
export const LMSTUDIO_TEMP_LEAD = "LM Studio couldn't create its temporary folder — restart LM Studio, then Test again.";

/** The friendly lead for that LM Studio failure, else null (the raw error stays available to the caller). */
export function lmStudioTempHint(error: string | null | undefined): string | null {
  return /\.lmstudio[\\/]+\.internal[\\/]+temp/i.test(error ?? "") ? LMSTUDIO_TEMP_LEAD : null;
}

/**
 * The model-list (`/models`) error line, shared by the picker and the card. An LM Studio temporary-folder
 * failure reads with its friendly lead instead of the raw path; anything else keeps the technical text.
 */
export function probeErrorText(error: string): string {
  return lmStudioTempHint(error) ?? `couldn't load models — ${error}`;
}
