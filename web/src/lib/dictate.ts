/**
 * P8 · S4 (change 42i): the dictation setup card's own helpers — no React, so they are unit-testable.
 *
 * The API publishes only a translate-target *code* (`translate_target`, always a string, default "en"),
 * so the English name of each language lives here. The same list is the picker's order: English first,
 * then alphabetical by name.
 */

export interface DictateLanguage {
  code: string;
  name: string;
}

/** Every code the API accepts, English first. Keep in step with the installer's allowlist. */
export const DICTATE_LANGUAGES: DictateLanguage[] = [
  { code: "en", name: "English" },
  { code: "ar", name: "Arabic" },
  { code: "zh", name: "Chinese" },
  { code: "cs", name: "Czech" },
  { code: "nl", name: "Dutch" },
  { code: "fr", name: "French" },
  { code: "de", name: "German" },
  { code: "el", name: "Greek" },
  { code: "he", name: "Hebrew" },
  { code: "hi", name: "Hindi" },
  { code: "id", name: "Indonesian" },
  { code: "it", name: "Italian" },
  { code: "ja", name: "Japanese" },
  { code: "ko", name: "Korean" },
  { code: "fa", name: "Persian" },
  { code: "pl", name: "Polish" },
  { code: "pt", name: "Portuguese" },
  { code: "ro", name: "Romanian" },
  { code: "ru", name: "Russian" },
  { code: "es", name: "Spanish" },
  { code: "sv", name: "Swedish" },
  { code: "th", name: "Thai" },
  { code: "tr", name: "Turkish" },
  { code: "uk", name: "Ukrainian" },
  { code: "ur", name: "Urdu" },
  { code: "vi", name: "Vietnamese" },
];

const BY_CODE = new Map(DICTATE_LANGUAGES.map((l) => [l.code, l.name]));

/** "ar" → "Arabic"; an unknown or missing code is shown as itself ("xx") — never a guess. */
export function languageName(code: string | null | undefined): string {
  const c = (code ?? "").trim().toLowerCase();
  if (!c) return "English";
  return BY_CODE.get(c) ?? c;
}

/** The chords the backend installs when `enable` is not given a pair. */
export const DEFAULT_CHORDS = { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" } as const;

/** One keydown, as much as the recorder needs (a DOM KeyboardEvent satisfies it). */
export interface ChordKey {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
}

const MODIFIERS = new Set(["Meta", "Control", "Alt", "Shift", "OS", "AltGraph"]);

/**
 * Keys that never type a character, so one can be a whole shortcut: F1–F24, Print, Pause, ScrollLock
 * (owner, 2026-10-27). Letters, digits, Space, Enter and Tab still need a modifier — a bare `D` would type
 * a `D` into whatever the owner is in. Keep in step with `parse_chord` / `valid_chord` in the app and the
 * installer, which refuse a solo key outside this set.
 */
const SOLO_NAMED = new Set(["Print", "Pause", "ScrollLock"]);

const FN_KEY = /^F([1-9]|1[0-9]|2[0-4])$/i;

/**
 * The final key as the app writes it: A–Z, 0–9, F1–F24, Print, Pause, ScrollLock. Anything else (arrows,
 * Tab…) is not a chord. The browser spells the print-screen key `PrintScreen`; the app calls it `Print`.
 */
function finalKey(key: string): string | null {
  if (/^[a-zA-Z]$/.test(key)) return key.toUpperCase();
  if (/^[0-9]$/.test(key)) return key;
  const fn = FN_KEY.exec(key);
  if (fn) return `F${fn[1]}`;
  const named = key === "PrintScreen" ? "Print" : key;
  return SOLO_NAMED.has(named) ? named : null;
}

/** Whether this key can be a shortcut on its own (`F8`, `Print`…), with no modifier. */
export function isSoloKey(key: string): boolean {
  return FN_KEY.test(key) || SOLO_NAMED.has(key);
}

/**
 * Whether a keydown is a modifier on its own (Meta, Control, Alt, Shift, …) — not a chord by itself.
 */
export function isModifierKey(key: string): boolean {
  return MODIFIERS.has(key);
}

/**
 * Build `Meta+Alt+D` from a keydown, modifiers in the order the app writes them (Meta, Ctrl, Alt,
 * Shift). Returns null for a modifier on its own and for keys that are not a shortcut. With no modifier
 * only a safe key stands alone (`F8`); anything else would be typed, not pressed as a shortcut.
 */
export function chordFromKey(e: ChordKey): string | null {
  if (isModifierKey(e.key)) return null;
  const last = finalKey(e.key);
  if (!last) return null;
  const parts: string[] = [];
  if (e.metaKey) parts.push("Meta");
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  if (e.shiftKey) parts.push("Shift");
  if (!parts.length) return isSoloKey(last) ? last : null;
  return [...parts, last].join("+");
}

/** A failed action whose error reads like a KDE shortcut clash — the only source of the KWin line. */
export function isShortcutConflict(error: string | null | undefined): boolean {
  return !!error && /taken|conflict|already (used|bound)|in use/i.test(error);
}
