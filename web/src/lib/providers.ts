import type { Provider, ProviderKind } from "../api/types";

export const KIND_INFO: Record<ProviderKind, { label: string; initials: string; base_url: string | null; placeholder: string; tag?: string }> = {
  anthropic: { label: "Claude", initials: "AN", base_url: null, placeholder: "claude-opus-5-5" },
  openai: { label: "OpenAI", initials: "OA", base_url: null, placeholder: "e.g. gpt-5" },
  opencode_zen: { label: "OpenCode Zen", initials: "OZ", base_url: "https://opencode.ai/zen/v1", placeholder: "choose a model…" },
  opencode_go: { label: "OpenCode Go", initials: "OG", base_url: "https://opencode.ai/zen/go/v1", placeholder: "e.g. glm-5.1", tag: "subscription" },
  openai_compatible: { label: "Custom", initials: "", base_url: null, placeholder: "model id" },
};

export function initials(p: Pick<Provider, "kind" | "label">): string {
  const k = KIND_INFO[p.kind]?.initials;
  if (k) return k;
  const w = p.label.trim().split(/\s+/);
  return ((w.length > 1 ? w[0][0] + w[1][0] : p.label.slice(0, 2)) || "··").toUpperCase();
}

/** Short kind label shown under the name (mockup: "anthropic", "openai", "opencode"). */
export function kindLabel(k: ProviderKind): string {
  return k === "opencode_zen" || k === "opencode_go" ? "opencode" : k === "openai_compatible" ? "openai-compatible" : k;
}

export const usable = (p: Provider) => p.enabled && p.has_key;

/** The provider the backend will use when POST /documents has no body. */
export function defaultProvider(list: Provider[] | null | undefined): Provider | null {
  if (!list?.length) return null;
  return list.find((p) => p.is_default && usable(p)) ?? list.find(usable) ?? null;
}
