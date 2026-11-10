/**
 * #73 (owner-approved 10 Nov): tone per app — the words and rules of the Tone per app section, the Dictation card's
 * Clean up row and the Dictation page, kept out of React so every row of the spec
 * (design/whisper-ui/mockups/p73-tone-per-app.md §4–§6) is unit-tested.
 *
 * `resolveTone` mirrors the server's order (app/src/whisper_app/dictation_tones.py `resolve`): a rule for
 * `site:<key>` · a rule for the app id · the site's built-in category · the app's built-in category · the default.
 * A `default` value follows the default tone. The console uses it for the draft preview and "Gets today"; the
 * server stays the truth (Try an app asks it once the section is saved).
 *
 * Only types are imported from the API.
 */
import type {
  Dictation,
  Tone,
  ToneAnswer,
  ToneBuiltinApp,
  ToneBuiltinSite,
  ToneCategory,
  ToneInfo,
  ToneRule,
  ToneSeen,
  ToneSettings,
  ToneValue,
} from "../api/types";

export const TONES: readonly Tone[] = ["light", "standard", "formal", "casual", "plain", "off"];
/** The default tone may not be Off (the API refuses it). */
export const DEFAULT_TONES: readonly Exclude<Tone, "off">[] = ["light", "standard", "formal", "casual", "plain"];
export const CATEGORIES: readonly ToneCategory[] = ["email", "chat", "code", "browser"];

export const TONE_WORD: Record<Tone, string> = { light: "Light", standard: "Standard", formal: "Formal", casual: "Casual", plain: "Plain", off: "Off" };
export const CATEGORY_LABEL: Record<ToneCategory, string> = { email: "Email", chat: "Chat", code: "Code & terminals", browser: "Browsers" };

/** What `GET` answers when nothing is stored (contract). */
export const DEFAULT_TONE_SETTINGS: ToneSettings = {
  default: "light",
  categories: { email: "formal", chat: "casual", code: "plain", browser: "default" },
  rules: [],
};

/** An answer the section can read (an older app or a proxy page can answer 200 with something else). */
export function isToneAnswer(r: unknown): r is ToneAnswer {
  const a = r as ToneAnswer | null;
  return (
    !!a && typeof a === "object" && !!a.settings && typeof a.settings === "object" && typeof a.settings.default === "string" &&
    !!a.settings.categories && typeof a.settings.categories === "object" && Array.isArray(a.settings.rules) &&
    !!a.builtin && Array.isArray(a.builtin.apps) && Array.isArray(a.builtin.sites) && Array.isArray(a.seen)
  );
}

export const isTone = (v: unknown): v is Tone => typeof v === "string" && (TONES as readonly string[]).includes(v);

/** `Formal`; `Default (Light)` for a value that follows the default tone. */
export function valueWord(v: ToneValue, def: ToneSettings["default"]): string {
  return v === "default" ? `Default (${TONE_WORD[def]})` : TONE_WORD[v];
}

/** The tone a value stands for (`default` → the default tone). */
export const effective = (v: ToneValue, def: ToneSettings["default"]): Tone => (v === "default" ? def : v);

// ---------------------------------------------------------------- matching
const fold = (s: string) => s.trim().toLowerCase();
const isSiteMatch = (m: string) => fold(m).startsWith("site:");
export const siteKeyOf = (m: string): string | null => (isSiteMatch(m) ? fold(m).slice(5).trim() : null);

/** A typed match the way the server stores it: trimmed; `site:` lower-cased. */
export function normaliseMatch(raw: string): string {
  const m = raw.trim();
  if (isSiteMatch(m)) return `site:${m.slice(5).trim().toLowerCase()}`;
  return m;
}

export function builtinAppOf(apps: readonly ToneBuiltinApp[], appId: string | null | undefined): ToneBuiltinApp | null {
  if (!appId) return null;
  const key = fold(appId);
  return apps.find((a) => !a.prefix && fold(a.id) === key) ?? apps.find((a) => a.prefix && key.startsWith(fold(a.id))) ?? null;
}

export const siteOf = (sites: readonly ToneBuiltinSite[], key: string | null | undefined): ToneBuiltinSite | null =>
  key ? sites.find((s) => s.key === fold(key)) ?? null : null;

export interface Resolved {
  tone: Tone;
  source: Exclude<ToneInfo["source"], "explicit">;
  /** The rule's match, the category, `site:<key>`, or null (default). */
  match: string | null;
}

/** The server's order (see the file header). */
export function resolveTone(
  settings: ToneSettings,
  builtin: ToneAnswer["builtin"],
  appId: string | null | undefined,
  site: string | null | undefined,
): Resolved {
  const def = settings.default;
  const rules = new Map(settings.rules.map((r) => [fold(r.match), r]));
  const known = siteOf(builtin.sites, site);
  if (known) {
    const r = rules.get(`site:${known.key}`);
    if (r) return { tone: effective(r.tone, def), source: "rule", match: r.match };
  }
  if (appId) {
    const r = rules.get(fold(appId));
    if (r) return { tone: effective(r.tone, def), source: "rule", match: r.match };
  }
  if (known) return { tone: effective(settings.categories[known.category], def), source: "site", match: `site:${known.key}` };
  const app = builtinAppOf(builtin.apps, appId);
  if (app) return { tone: effective(settings.categories[app.category], def), source: "category", match: app.category };
  return { tone: def, source: "default", match: null };
}

/** The "why" after a tone tag: `Email (built-in)`, `Email (built-in site Gmail)`, `your rule`, `default`. */
export function resolvedWhy(r: Pick<Resolved, "source" | "match">, sites: readonly ToneBuiltinSite[]): string {
  if (r.source === "rule") return "your rule";
  if (r.source === "default") return "default";
  if (r.source === "site") {
    const s = siteOf(sites, siteKeyOf(r.match ?? ""));
    return s ? `${CATEGORY_LABEL[s.category]} (built-in site ${s.name})` : "built-in site";
  }
  const cat = r.match as ToneCategory;
  return CATEGORY_LABEL[cat] ? `${CATEGORY_LABEL[cat]} (built-in)` : "built-in";
}

/** Try an app's input → the resolve body: `site:gmail` → site, anything else → an app id. */
export function tryTarget(raw: string): { app_id?: string; site?: string } | null {
  const m = raw.trim();
  if (!m) return null;
  const key = siteKeyOf(m);
  return key != null ? { site: key } : { app_id: m };
}

// ---------------------------------------------------------------- the editor's words
/** `3 rules`, `1 rule`. */
export const rulesWord = (n: number) => `${n} rule${n === 1 ? "" : "s"}`;

/** The tile's value: `email Formal · chat Casual · code Plain · others Light`. */
export function tileSummary(s: ToneSettings): string {
  const w = (c: ToneCategory) => TONE_WORD[effective(s.categories[c], s.default)];
  return `email ${w("email")} · chat ${w("chat")} · code ${w("code")} · others ${TONE_WORD[s.default]}`;
}

/** The label of a rule: its saved name, a built-in app or site name, an app seen lately, else the match. */
export function ruleName(r: Pick<ToneRule, "match" | "name">, data: Pick<ToneAnswer, "builtin" | "seen"> | null): string {
  if (r.name?.trim()) return r.name.trim();
  return knownName(r.match, data) ?? r.match;
}

/** A name for an app id / `site:<key>` from the built-ins and the apps seen lately; null when unknown. */
export function knownName(match: string, data: Pick<ToneAnswer, "builtin" | "seen"> | null): string | null {
  if (!data) return null;
  const key = siteKeyOf(match);
  if (key != null) {
    const s = siteOf(data.builtin.sites, key);
    return s ? `${s.name} (site)` : null;
  }
  const seen = data.seen.find((x) => !x.site && x.app_id && fold(x.app_id) === fold(match));
  if (seen?.name) return seen.name;
  const app = data.builtin.apps.find((a) => !a.prefix && fold(a.id) === fold(match));
  return app?.name ?? null;
}

/** Why a typed rule can't be added; null = it can. */
export function addRuleError(raw: string, rules: readonly ToneRule[], data: Pick<ToneAnswer, "builtin" | "seen"> | null, def: ToneSettings["default"]): string | null {
  const m = normaliseMatch(raw);
  if (!m) return "Type an app id (com.apple.Notes) or site:gmail.";
  if (m.length > 200) return "That id is too long (200 characters at most).";
  const key = siteKeyOf(m);
  if (key != null && data && !siteOf(data.builtin.sites, key)) {
    return `Unknown site — use one of ${data.builtin.sites.map((s) => `site:${s.key}`).join(", ")}.`;
  }
  const dup = rules.find((r) => fold(r.match) === fold(m));
  if (dup) return `${ruleName(dup, data)} already has a rule (${valueWord(dup.tone, def)}) — change it in the list.`;
  return null;
}

/** The match a recently seen app gets as a rule: its site key when it had one, else its app id. */
export const seenMatch = (s: ToneSeen): string => (s.site ? `site:${s.site}` : s.app_id ?? "");

/** `Google Chrome · Gmail`, `Mail`. */
export function seenName(s: ToneSeen, sites: readonly ToneBuiltinSite[]): string {
  const app = s.name?.trim() || s.app_id || "Unknown app";
  if (!s.site) return app;
  return `${app} · ${siteOf(sites, s.site)?.name ?? s.site}`;
}

/** How many edits the draft holds against the saved settings (default, each category, each rule added/removed/changed). */
export function changeCount(base: ToneSettings, draft: ToneSettings): number {
  let n = base.default === draft.default ? 0 : 1;
  for (const c of CATEGORIES) if (base.categories[c] !== draft.categories[c]) n++;
  const key = (r: ToneRule) => `${r.tone}|${r.name ?? ""}`;
  const a = new Map(base.rules.map((r) => [fold(r.match), key(r)]));
  const b = new Map(draft.rules.map((r) => [fold(r.match), key(r)]));
  for (const [k, t] of b) if (!a.has(k) || a.get(k) !== t) n++;
  for (const k of a.keys()) if (!b.has(k)) n++;
  return n;
}

/**
 * A save while someone else saved (#69 "Changed elsewhere"): the PUT is a full replace, so the draft is rebased onto
 * the newest server value — your edits (against the base you started from) win, everything you didn't touch keeps
 * the server's value. Rules: the server's list, minus the ones you removed, with yours changed in place and your new
 * ones appended.
 */
export function rebaseTones(base: ToneSettings, draft: ToneSettings, server: ToneSettings): ToneSettings {
  const out: ToneSettings = {
    default: draft.default !== base.default ? draft.default : server.default,
    categories: { ...server.categories },
    rules: [],
  };
  for (const c of CATEGORIES) if (draft.categories[c] !== base.categories[c]) out.categories[c] = draft.categories[c];
  const baseBy = new Map(base.rules.map((r) => [fold(r.match), r]));
  const draftBy = new Map(draft.rules.map((r) => [fold(r.match), r]));
  const removed = new Set([...baseBy.keys()].filter((k) => !draftBy.has(k)));
  const edited = (k: string) => {
    const d = draftBy.get(k);
    const b = baseBy.get(k);
    return !!d && (!b || b.tone !== d.tone || (b.name ?? null) !== (d.name ?? null));
  };
  const seen = new Set<string>();
  for (const r of server.rules) {
    const k = fold(r.match);
    if (removed.has(k) || seen.has(k)) continue;
    seen.add(k);
    out.rules.push(edited(k) ? draftBy.get(k)! : r);
  }
  for (const r of draft.rules) {
    const k = fold(r.match);
    if (seen.has(k)) continue;
    // a rule of the base that the server no longer has and you didn't edit was removed elsewhere: stay removed
    if (baseBy.has(k) && !edited(k)) continue;
    seen.add(k);
    out.rules.push(r);
  }
  return out;
}

export const sameSettings = (a: ToneSettings | null | undefined, b: ToneSettings | null | undefined) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** A 422's detail in words + the rule it names (0-based): `rules[1].match: duplicate` → `Rule 2: duplicate`. */
export function saveRefusal(detail: string | null | undefined): { text: string; rule: number | null } {
  const d = (detail ?? "").trim();
  const m = d.match(/^rules\[(\d+)\](?:\.\w+)?:\s*(.*)$/);
  if (m) return { text: `Rule ${Number(m[1]) + 1}: ${m[2]}`, rule: Number(m[1]) };
  return { text: d || "The app refused these settings.", rule: null };
}

/** The Built-in table's apps line: `Mail, Outlook, Spark, Thunderbird · sites Gmail, Outlook`. */
export function categoryApps(cat: ToneCategory, builtin: ToneAnswer["builtin"], platform: "mac" | "linux" | null): { short: string; full: string } {
  const names = (list: ToneBuiltinApp[]) => [...new Set(list.filter((a) => a.category === cat).map((a) => a.name))];
  const mine = platform ? names(builtin.apps.filter((a) => a.platform === platform)) : names(builtin.apps);
  const all = names(builtin.apps);
  const sites = builtin.sites.filter((s) => s.category === cat).map((s) => s.name);
  const tail = cat === "browser" ? " · a known site follows its category, other sites the default" : sites.length ? ` · sites ${sites.join(", ")}` : "";
  return { short: `${(mine.length ? mine : all).join(", ")}${tail}`, full: `${all.join(", ")}${tail}` };
}

// ---------------------------------------------------------------- the Dictation page (spec §6)
/** Site names the page knows without reading the settings (the contract's fixed list). */
export const SITE_NAMES: Record<string, string> = { gmail: "Gmail", outlook: "Outlook", slack: "Slack", whatsapp: "WhatsApp", teams: "Teams", discord: "Discord" };
export const siteName = (key: string) => SITE_NAMES[key] ?? key.charAt(0).toUpperCase() + key.slice(1);

export interface ToneWords {
  /** The tone word: `Formal`. */
  tone: string;
  /** `Formal · Mail`, `Casual · Slack (site)`, `Light · default`, `Light` (an explicit style). */
  short: string;
  /** The opened take's why: `built-in: Email`, `your rule`, `no rule or category for Pages`. */
  why: string;
  off: boolean;
  plain: boolean;
}

type StepTone = { style?: string | null; tone?: ToneInfo; status?: string };

/**
 * The tone on a take's clean-up / translate step, or null on an older take (no `tone`: the step stays as it was).
 * `where` = the app name, `<Site> (site)` for a site match, `default` for the default tone.
 */
export function toneWords(step: StepTone | undefined, d: Pick<Dictation, "app" | "client">): ToneWords | null {
  const t = step?.tone;
  if (!step || !t) return null;
  const style = step.style ?? (step.status === "skipped" ? "off" : null);
  const tone = isTone(style) ? TONE_WORD[style] : style ? style.charAt(0).toUpperCase() + style.slice(1) : "";
  const off = style === "off" || step.status === "skipped";
  const plain = style === "plain";
  const app = d.app?.name?.trim() || (d.client === "linux" ? "Linux desktop" : "this app");
  const browser = d.app?.name?.trim() || "the browser";
  const site = siteKeyOf(t.match ?? "") ?? (t.source === "site" ? d.app?.site ?? null : null);
  const where = t.source === "explicit" ? "" : t.source === "default" ? "default" : site ? `${siteName(site)} (site)` : app;
  let why: string;
  switch (t.source) {
    case "rule": why = "your rule"; break;
    case "category": why = `built-in: ${CATEGORY_LABEL[t.match as ToneCategory] ?? t.match ?? "category"}`; break;
    case "site": {
      const cat = SITE_CATEGORY[site ?? ""];
      why = `built-in site in ${browser}${cat ? `: ${CATEGORY_LABEL[cat]}` : ""}`;
      break;
    }
    case "default": why = `no rule or category for ${app}`; break;
    default: why = "the style the app sent";
  }
  const word = tone || (off ? "Off" : "");
  // a translation with Off or Plain sends no style line (`style: null`): nothing to say about the tone
  if (!word) return null;
  return { tone: word, short: where ? `${word} · ${where}` : word, why, off, plain };
}
const SITE_CATEGORY: Record<string, ToneCategory> = { gmail: "email", outlook: "email", slack: "chat", whatsapp: "chat", teams: "chat", discord: "chat" };
