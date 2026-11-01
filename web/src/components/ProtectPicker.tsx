/**
 * Owner change (1 Nov, built directly): GPU sharing's "Protected (keep loaded)" as one compact dropdown with
 * checkboxes, so a long LM Studio model list never fills the card. The closed control says what is protected
 * ("None protected" · the one key · "3 models protected"); it opens a panel with one checkbox per model (a filter
 * box once there are more than FILTER_AT), the "loaded by this app" / "not in LM Studio now" notes on the rows and
 * the 50-model limit. Every tick saves at once (the parent's `onToggle`), as the inline list did.
 *
 * The panel renders through the shared PortalMenu (on `document.body`), so it sits above the card and every row.
 * Keyboard: the button opens it (focus goes to the filter, else the first box); Esc closes it and returns focus to
 * the button; Tab past the last control (or Shift+Tab before the first) closes it and moves on from the button.
 * An outside click closes it too (focus back on the button when it was inside the panel).
 */
import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { PortalMenu } from "./ExportBar";
import { protectSummary } from "../lib/gpuShare";

/** A filter box appears once the list is longer than this. */
export const FILTER_AT = 6;

export type ProtectRow = { key: string; ours: boolean; missing: boolean };

export function ProtectPicker({
  rows,
  selected,
  max,
  busy,
  label,
  hintId,
  onToggle,
}: {
  rows: ProtectRow[];
  selected: string[];
  max: number;
  busy: boolean;
  label: string;
  hintId: string;
  onToggle: (key: string, on: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const btn = useRef<HTMLButtonElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement | null>(null);
  const id = useId();
  const labId = `${id}-l`;
  const btnId = `${id}-b`;
  const popId = `${id}-p`;

  const close = useCallback((refocus: boolean) => {
    setOpen(false);
    setQ("");
    if (refocus) btn.current?.focus({ preventScroll: true });
  }, []);

  // Outside click: anywhere but the button's wrapper and the (portalled) panel.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (wrap.current?.contains(t) || pop.current?.contains(t)) return;
      close(!!pop.current?.contains(document.activeElement));
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open, close]);

  // The panel mounts once it is positioned: focus the filter (or the first box) the moment it exists. Review S3: on a
  // touch screen the first box instead — focusing the filter would raise the on-screen keyboard, and its resize
  // could close the panel.
  const popRef = useCallback((el: HTMLDivElement | null) => {
    pop.current = el;
    if (!el) return;
    const coarse = typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
    const search = coarse ? null : el.querySelector<HTMLElement>("input[type=search]");
    (search ?? el.querySelector<HTMLElement>("input[type=checkbox]") ?? el)?.focus({ preventScroll: true });
  }, []);

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close(true);
      return;
    }
    if (e.key !== "Tab" || !pop.current) return;
    const items = [...pop.current.querySelectorAll<HTMLElement>("input")].filter((i) => !(i as HTMLInputElement).disabled);
    const first = items[0];
    const last = items[items.length - 1];
    // Leaving the panel: put focus back on the button and let the browser move on from there.
    if ((!e.shiftKey && document.activeElement === last) || (e.shiftKey && document.activeElement === first)) close(true);
  };

  const filter = rows.length > FILTER_AT;
  const needle = q.trim().toLowerCase();
  const shown = needle ? rows.filter((r) => r.key.toLowerCase().includes(needle)) : rows;
  const full = selected.length >= max;
  const sum = protectSummary(selected);

  return (
    <div className="p58prot" ref={wrap}>
      <span className="lab" id={labId}>{label}</span>
      <button
        ref={btn}
        id={btnId}
        type="button"
        className="sel p58pb"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        aria-labelledby={`${labId} ${btnId}`}
        aria-describedby={hintId}
        onClick={() => (open ? close(false) : setOpen(true))}
      >
        <span className={sum.mono ? "mono" : undefined}>{sum.text}</span>
      </button>
      {open && (
        <PortalMenu anchor={btn} onClose={() => close(false)} width={380} align="start">
          <div ref={popRef} id={popId} className="p58pop" role="dialog" tabIndex={-1} aria-labelledby={labId} aria-busy={busy || undefined} onKeyDown={onKey}>
            {filter && (
              <input
                type="search"
                className="p58pf"
                placeholder="Filter models"
                aria-label="Filter models"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            )}
            <div className="p58pl" role="group" aria-label={label} aria-describedby={hintId}>
              {shown.map((r) => {
                const on = selected.includes(r.key);
                return (
                  <label key={r.key} className="p58pi">
                    <input
                      type="checkbox"
                      checked={on}
                      disabled={!on && full}
                      // A save in flight: the box keeps focus (aria-disabled), but a tick waits for the answer.
                      aria-disabled={busy || undefined}
                      onChange={(e) => {
                        if (!busy) onToggle(r.key, e.target.checked);
                      }}
                    />
                    <span>
                      <span className="mono">{r.key}</span>
                      {r.ours && <small> · loaded by this app</small>}
                      {r.missing && <small> · not in LM Studio now</small>}
                    </span>
                  </label>
                );
              })}
              {shown.length === 0 && <p className="p58pe">No model matches “{q.trim()}”.</p>}
            </div>
            <div className="p58pft" role="status">
              {busy
                ? "Saving…"
                : full
                  ? `${selected.length} of ${max} — the most you can protect. Untick one to pick another.`
                  : `${selected.length} of ${max} protected`}
            </div>
          </div>
        </PortalMenu>
      )}
    </div>
  );
}
