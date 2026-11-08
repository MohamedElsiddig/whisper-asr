/**
 * #69a (approved 8 Nov): the "Changed elsewhere · Reload" note. Shown only while a form is dirty and the same data
 * changed somewhere else; never a toast or a page banner. `role="status"` (polite): focus never moves. Reload is a
 * secondary button (Save stays the card's only primary). Removed elsewhere: amber, Save is off, Close.
 */
import { changedSentence } from "../lib/remoteDraft";

const INFO = (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>
);
const WARN = (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z" /><path d="M12 10v4M12 17h.01" /></svg>
);

export function ChangedElsewhere({
  show = true,
  changed,
  overlap = [],
  removed = false,
  onReload,
  onClose,
  what = "settings",
  noun = "settings",
  thing = "item",
  removedText,
}: {
  /**
   * S2: the slot (`role="status"`) is always in the page and only its content comes and goes, so a screen reader
   * announces the note when it appears. Callers render the component unconditionally and pass `show`.
   */
  show?: boolean;
  /** Labels of the fields with new values (up to 3 are named; 4+ = "N settings"). */
  changed: readonly string[];
  /** Labels you also edited ("Save keeps your Audio; Reload shows theirs"). */
  overlap?: readonly string[];
  removed?: boolean;
  onReload?: () => void;
  onClose?: () => void;
  /** For Reload's label: "Reload <what> — shows the new values and discards your edits". */
  what?: string;
  /** The plural for 4+ fields ("settings", "fields"). */
  noun?: string;
  /** For a form that can't name its fields: "This <thing> has new values". */
  thing?: string;
  /** Removed elsewhere: the sentence after the bold lead. */
  removedText?: string;
}) {
  return (
    <div className="chgslot" role="status" aria-live="polite">
      {!show ? null : removed ? (
        <div className="chg warn">
          {WARN}
          <span className="t"><b>Removed elsewhere</b> · {removedText ?? `This ${thing} was removed, so it can't be saved.`}</span>
          {onClose && <button type="button" className="btn sm" aria-label="Close the form" onClick={onClose}>Close</button>}
        </div>
      ) : (
        <div className="chg">
          {INFO}
          <span className="t"><b>Changed elsewhere</b> · {changedSentence(changed, overlap, noun, thing)}</span>
          {onReload && (
            <button type="button" className="btn sm" aria-label={`Reload ${what} — shows the new values and discards your edits`} onClick={onReload}>
              Reload
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** The overlap chip on a row you also edited: `Elsewhere: 30 days`. */
export function ElsewhereChip({ value }: { value: string }) {
  return <span className="chg-else" title="The value saved elsewhere">Elsewhere: {value}</span>;
}
