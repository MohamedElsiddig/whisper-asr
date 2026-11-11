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
/** #74: `edit` (Edit selection) follows Toggle/Hold's pattern — owner, 10 Nov. */
/** #75-2: `assistant` (Ask assistant), owner A1. */
export const DEFAULT_CHORDS = { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E", assistant: "Meta+Alt+A" } as const;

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

/**
 * Owner decision 2026-10-27 (option A): Dictate and Translate may not share a shorthand. KDE keeps one grab per
 * chord and silently drops the second registration, so a pair the owner believes is set leaves one key dead with
 * no error anywhere — the pair is refused instead. One sentence in one place: `host.CHORD_CLASH` (the app's 422),
 * `CHORD_CLASH` in worker/dictate-install.sh, and here, so every layer says exactly the same thing.
 */
export const CHORD_CLASH = "That combination is already used by Dictate/Translate — choose another.";

/**
 * The comparison form of a chord — the same fold as the app's `host.chord_key`, so the card refuses exactly the
 * pairs the backend does. Neither case (`F8`/`f8`) nor the order of the modifiers (`Ctrl+Meta+D`/`Meta+Ctrl+D`)
 * tells two shortcuts apart: KGlobalAccel matches a grab on the key plus the modifier bits, not on the spelling.
 */
export function chordKey(chord: string | null | undefined): string {
  const parts = (chord ?? "").trim().toLowerCase().split("+");
  if (parts.length === 1) return parts[0];
  return [...parts.slice(0, -1).sort(), parts[parts.length - 1]].join("+");
}

/** Whether two chords are the same shortcut. A blank side never clashes: there is nothing to collide with. */
export function sameChord(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a?.trim() || !b?.trim()) return false;
  return chordKey(a) === chordKey(b);
}

/** The pair rule (decision A) — the image of `host.chords_clash(dictate, translate)`. */
export function chordsClash(
  dictate: string | null | undefined,
  translate: string | null | undefined,
): boolean {
  return sameChord(dictate, translate);
}

/**
 * A failed action whose error reads like KDE refusing the grab — the only source of the KWin line. Narrowed
 * 2026-10-27: `CHORD_CLASH` also says "already used", and our own sentence must be shown verbatim on the row,
 * never as the KWin copy, so the error has to name KDE (or say "shortcut conflict") as well.
 */
export function isShortcutConflict(error: string | null | undefined): boolean {
  if (!error) return false;
  if (/\bshortcut conflict\b/i.test(error)) return true;
  if (!/\bkwin\b|\bkde\b|kglobalaccel/i.test(error)) return false;
  return /taken|conflict|already (used|bound)|in use/i.test(error);
}

// ---------------------------------------------------------------- G2-S2 (#55e): the Mac card
/** The Mac app's defaults (dictate/mac DictateCore `Chord.defaultDictate/defaultTranslate`): ⌃⌥D / ⌃⌥T. */
export const MAC_DEFAULT_CHORDS = { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" } as const;

/** #59 single keys stored in the chord slot (dictate/testdata/single-keys.json → `mac`). */
const MAC_SINGLE: Record<string, string> = { rightmeta: "Right ⌘", fn: "Fn 🌐", rightalt: "Right ⌥" };

/** Whether a stored value is a #59 single key (`RightMeta`, `Fn`, `RightAlt`), not a chord. */
export const isMacSingleKey = (chord: string | null | undefined) => !!chord && chord.trim().toLowerCase() in MAC_SINGLE;

const MAC_GLYPHS: [string, string][] = [["ctrl", "⌃"], ["alt", "⌥"], ["shift", "⇧"], ["meta", "⌘"]];
const SOLO_CANON: Record<string, string> = { print: "Print", pause: "Pause", scrolllock: "ScrollLock" };

/**
 * `Ctrl+Alt+D` → `⌃⌥D`, in Apple's ⌃⌥⇧⌘ order — the same as `host.mac_display` (modifier names in any case, the
 * key upper-cased, Print/Pause/ScrollLock spelled out); a #59 single key reads `Right ⌘`. Anything unparseable is
 * shown as it is stored, never dropped.
 */
export function macChord(chord: string | null | undefined): string {
  const raw = (chord ?? "").trim();
  if (!raw) return "";
  const single = MAC_SINGLE[raw.toLowerCase()];
  if (single) return single;
  const parts = raw.split("+");
  const last = parts[parts.length - 1];
  const key = SOLO_CANON[last.toLowerCase()] ?? last.toUpperCase();
  const mods = new Set(parts.slice(0, -1).map((m) => m.toLowerCase()));
  return MAC_GLYPHS.filter(([m]) => mods.has(m)).map(([, g]) => g).join("") + key;
}

// ---------------------------------------------------------------- L12: the Linux card's single keys
/**
 * The Linux single keys a lone modifier can be (L12 step 3), as `shortcuts` publishes them in storage spelling.
 * Copy source: `dictate/linux/dictate_core.py` `SINGLE_KEY_LABELS` ("RightCtrl"/"RightAlt"/"RightMeta"; its
 * `Fn` entry is a refusal on Linux, so it is not a label here). A single key is stored in the chord slot, so it
 * is what the API reports as the shortcut in force — `chords` carries the stored chord beside it.
 *
 * Deliberately NOT part of `MAC_SINGLE`: on a Mac `Ctrl` is ⌃, and dictate/testdata/single-keys.json says
 * RightCtrl is not a Mac single key. The two maps must never be merged.
 */
export const LINUX_SINGLE: Record<string, string> = {
  rightctrl: "Right Ctrl",
  rightalt: "Right Alt",
  rightmeta: "Right Super",
};

/** Whether a stored value is a Linux single key (`RightCtrl`, `RightAlt`, `RightMeta`), not a chord. */
export const isLinuxSingleKey = (chord: string | null | undefined) =>
  !!chord && Object.hasOwn(LINUX_SINGLE, chord.trim().toLowerCase());

/**
 * How a stored value reads on Linux: a single key gets its label (`RightCtrl` → `Right Ctrl`), anything else is
 * the stored chord as it is (`Meta+Alt+D`) — the mirror of `macChord`, without the Apple glyphs.
 */
export function linuxChord(chord: string | null | undefined): string {
  const raw = (chord ?? "").trim();
  if (!raw) return "";
  return LINUX_SINGLE[raw.toLowerCase()] ?? raw;
}

/**
 * Why a Mac refuses this chord as a dictation shortcut, or null — a line-for-line copy of `host.mac_chord_refusal`
 * (which mirrors DictateCore `Chord.parse` + `hotKeyRefusal`), same order and same sentences, so the card refuses
 * exactly what the API and the app refuse, before any request:
 * single key → fine · F21–F24 (no Mac key, solo or in a chord) · ⌥ / ⌥⇧ alone · a solo-able key (F-key, Print…)
 * → fine · ⇧ alone · ⌘ / ⌘⇧ (⌘V named).
 */
export function macChordRefusal(chord: string): string | null {
  if (isMacSingleKey(chord)) return null;
  const parts = chord.trim().toLowerCase().split("+");
  const key = parts[parts.length - 1];
  const mods = new Set(parts.slice(0, -1));
  const is = (...want: string[]) => mods.size === want.length && want.every((m) => mods.has(m));
  const shown = macChord(chord);
  if (/^f2[1-4]$/.test(key)) return `${shown} isn't on a Mac keyboard — pick F1–F20.`;
  if (is("alt") || is("alt", "shift")) return `${shown} is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘.`;
  if (isSoloKey(SOLO_CANON[key] ?? key)) return null;
  if (is("shift")) return `${shown} is how you type — add ⌃, ⌥ or ⌘.`;
  if (mods.has("meta") && [...mods].every((m) => m === "meta" || m === "shift")) {
    if (is("meta") && key === "v") return "⌘V is how Whisper Dictate pastes — pick another.";
    return `${shown} is a standard Mac shortcut — add ⌃ or ⌥.`;
  }
  return null;
}

/**
 * Review W2: the key a Mac recorder means. Option rewrites `KeyboardEvent.key` (⌥D is `∂`, ⌥5 is `∞`), so the final
 * key comes from the physical `code` (`KeyD` → `D`, `Digit5` → `5`, `F5`, `PrintScreen` → `Print`); `key` is only the
 * fallback when there is no code.
 */
export function macChordFromKey(e: ChordKey & { code?: string }): string | null {
  const code = e.code ?? "";
  const fromCode = /^Key([A-Z])$/.exec(code)?.[1]
    ?? /^Digit([0-9])$/.exec(code)?.[1]
    ?? (FN_KEY.test(code) ? code.toUpperCase() : null)
    ?? (code === "PrintScreen" ? "Print" : code === "Pause" || code === "ScrollLock" ? code : null);
  return chordFromKey(fromCode ? { ...e, key: fromCode } : e);
}
