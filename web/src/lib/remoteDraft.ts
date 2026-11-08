/**
 * #69a (approved 8 Nov): a form and the same data changed elsewhere.
 *
 * `useRemoteDraft(server, dirty, opts)` keeps the snapshot the form started from (`base`):
 *   - a **clean** form follows the server: `base` moves to the fresh value and the caller's draft is reset from it
 *     (silently, no note — owner: no highlight);
 *   - a **dirty** form keeps `base` (so the draft and "what you changed" stay yours) and reports which fields
 *     changed elsewhere (`changed`), and which of those you also edited (`overlap`);
 *   - `reload()` takes the server's value (the draft is reset from it) and sets `reloaded`;
 *   - `adopt(v)` after your own Save (the answer is the new base);
 *   - `removed`: the item is gone on the server (`server === null` with `removable`).
 * The event carries no data: the card refetches its topic and this diff names the fields.
 */
import { useCallback, useEffect, useRef, useState } from "react";

/** A field's label, keyed by the server object's own key. */
export type FieldLabels = Record<string, string>;

export interface RemoteDraftOpts {
  /** The fields this form edits, with their labels (only these are compared and named). */
  fields?: FieldLabels;
  /** Keys of `fields` you edited in this form (the overlap copy and its chips); a function gets the base. */
  edited?: readonly string[] | ((base: never) => readonly string[]);
  /** `server === null` means the item was removed elsewhere (a worker, a provider). `undefined` = not known yet. */
  removable?: boolean;
  /** Field equality (default: JSON). */
  same?: (key: string, a: unknown, b: unknown) => boolean;
}

export interface RemoteDraft<T> {
  /** The value the draft was taken from. A new identity = reset the draft from it. */
  base: T | null;
  /** Keys of `fields` whose server value differs from `base` (only while dirty). */
  changedKeys: string[];
  /** Their labels. */
  changed: string[];
  /** Keys you also edited. */
  overlapKeys: string[];
  /** Their labels. */
  overlap: string[];
  removed: boolean;
  /** The server's value for a key (the `Elsewhere: 30 days` chip). */
  theirs: (key: string) => unknown;
  reload: () => void;
  adopt: (v: T) => void;
  /** Set by `reload()`; cleared by the caller (an edit, a save) through `clearReloaded`. */
  reloaded: boolean;
  clearReloaded: () => void;
}

const jsonSame = (_k: string, a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/**
 * `dirty` may be a function of the base: a form whose "what you changed" is measured against the snapshot it started
 * from (SettingsCard builds its patch that way) can't know it before the hook has returned the base.
 */
export function useRemoteDraft<T>(server: T | null | undefined, dirtyArg: boolean | ((base: T | null) => boolean), opts: RemoteDraftOpts = {}): RemoteDraft<T> {
  const [base, setBase] = useState<T | null>(server ?? null);
  const dirty = typeof dirtyArg === "function" ? dirtyArg(base) : dirtyArg;
  const [reloaded, setReloaded] = useState(false);
  const same = opts.same ?? jsonSame;
  const fields = opts.fields;
  const keys = fields ? Object.keys(fields) : null;
  const rec = (v: unknown) => (v ?? {}) as Record<string, unknown>;

  const differs = (a: T, b: T): string[] => {
    if (!keys) return same("*", a, b) ? [] : ["*"];
    return keys.filter((k) => !same(k, rec(a)[k], rec(b)[k]));
  };

  // Every render: a clean form follows the server; a dirty one holds its base.
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  useEffect(() => {
    if (server === undefined || server === null) return;
    if (base === null) {
      setBase(server);
      return;
    }
    if (server !== base && !dirtyRef.current && differs(server, base).length) setBase(server);
  });

  const changedKeys = dirty && base !== null && server != null ? differs(server, base) : [];
  const ed = opts.edited;
  const edited = new Set<string>(typeof ed === "function" ? (base === null ? [] : (ed as (b: T) => readonly string[])(base)) : ed ?? []);
  const overlapKeys = changedKeys.filter((k) => edited.has(k));
  const label = (k: string) => (fields?.[k] ?? k);

  const serverRef = useRef(server);
  serverRef.current = server;
  const reload = useCallback(() => {
    const s = serverRef.current;
    if (s == null) return;
    setBase(s);
    setReloaded(true);
  }, []);
  const adopt = useCallback((v: T) => {
    setBase(v);
    setReloaded(false);
  }, []);
  const clearReloaded = useCallback(() => setReloaded(false), []);

  return {
    base,
    changedKeys,
    changed: changedKeys.filter((k) => k !== "*").map(label),
    overlapKeys,
    overlap: overlapKeys.map(label),
    removed: !!opts.removable && base !== null && server === null,
    theirs: (k: string) => rec(server)[k],
    reload,
    adopt,
    reloaded,
    clearReloaded,
  };
}

/** "Audio", "Audio and Documents", "Audio, Documents and Quiet speech". */
export function joinNames(names: readonly string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/**
 * The note's sentence after the bold lead. Up to 3 names; 4 or more = "N settings". `noun` is that plural
 * ("settings", "fields"). No names (a form that can't name them): "This <thing> has new values".
 */
export function changedSentence(changed: readonly string[], overlap: readonly string[], noun = "settings", thing = "item"): string {
  const n = changed.length;
  const what = n === 0 ? `This ${thing} has new values.` : n >= 4 ? `${n} ${noun} have new values.` : `${joinNames(changed)} ${n === 1 ? "has a new value" : "have new values"}.`;
  if (!overlap.length) return `${what} Your edits are kept.`;
  const mine = overlap.length >= 4 ? `${overlap.length} ${noun}` : joinNames(overlap);
  return `${what} Save keeps your ${mine}; Reload shows theirs.`;
}

/** The message a form shows in its header after Reload (the existing `.smsg ok`). */
export const RELOADED_TEXT = "Reloaded · new values shown";
