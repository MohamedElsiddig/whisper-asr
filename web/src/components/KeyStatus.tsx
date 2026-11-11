/**
 * A65: the line under a key field (option A, an inline status line, aria-live): grey "checking…", green
 * "Key works · 42 models", amber "This looks like a Claude key", red "Key rejected". It says nothing for an empty
 * field. The words come from `lib/keys.ts`; the key itself is never shown or logged here.
 */
import type { KeyFormat, Live } from "../lib/keys";

export function KeyStatus({ id, fmt, live, onStrip }: { id: string; fmt: KeyFormat; live: Live; onStrip?: (v: string) => void }) {
  let tone: "ok" | "bad" | "warn" | "none" = "none";
  let text: string | null = null;
  if (fmt.state === "bad") {
    tone = "bad";
    text = fmt.message;
  } else {
    if (fmt.state === "warn") {
      tone = "warn";
      text = fmt.message;
    }
    if (live.state === "checking") {
      text = text ? `${text} · checking…` : "checking…";
    } else if (live.state === "done" && live.text) {
      tone = live.tone === "ok" ? "ok" : live.tone === "bad" ? "bad" : live.tone === "warn" ? "warn" : tone;
      text = fmt.state === "warn" && live.tone !== "bad" ? `${fmt.message} · ${live.text}` : live.text;
      if (live.tone === "info" && fmt.state !== "warn") tone = "none";
    }
  }
  return (
    <span id={id} className={`keyst ${tone}`} role="status" aria-live="polite">
      {text}
      {fmt.state === "bad" && fmt.stripped && onStrip && (
        <button type="button" className="btn sm ghost" onClick={() => onStrip(fmt.stripped!)}>Remove “Bearer ”</button>
      )}
    </span>
  );
}
