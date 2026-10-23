import { useRef } from "react";

export interface SectionTab<T extends string> {
  id: T;
  label: string;
  /** Real number only (e.g. worker rows); falsy or 0 renders no chip. */
  count?: number | null;
}

/**
 * Design change 32a (approved): the System page's section tabs.
 * WAI-ARIA tabs with a roving tabindex: the strip is one Tab stop, ←/→ wrap, Home/End jump, and
 * selection follows focus. The panels live in the page (`role="tabpanel"`, `aria-labelledby`).
 */
export function SectionTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
}: {
  tabs: SectionTab<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const selected = tabs.some((t) => t.id === value) ? value : tabs[0]?.id;

  const move = (to: number) => {
    const next = tabs[(to + tabs.length) % tabs.length];
    if (!next) return;
    onChange(next.id);
    refs.current[next.id]?.focus();
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const focused = tabs.findIndex((t) => refs.current[t.id] === document.activeElement);
    const cur = focused >= 0 ? focused : tabs.findIndex((t) => t.id === selected);
    if (cur < 0) return;
    if (e.key === "ArrowRight") move(cur + 1);
    else if (e.key === "ArrowLeft") move(cur - 1);
    else if (e.key === "Home") move(0);
    else if (e.key === "End") move(tabs.length - 1);
    else return;
    e.preventDefault();
  };

  return (
    <div className="stbar">
      <div className="sttabs" role="tablist" aria-label={label} onKeyDown={onKeyDown}>
        {tabs.map((t) => {
          const on = t.id === selected;
          const count = t.count && t.count > 0 ? t.count : null;
          return (
            <button
              key={t.id}
              ref={(el) => {
                refs.current[t.id] = el;
              }}
              type="button"
              role="tab"
              id={`sttab-${t.id}`}
              aria-selected={on}
              aria-controls={`stpanel-${t.id}`}
              aria-label={count != null ? `${t.label}, ${count}` : undefined}
              tabIndex={on ? 0 : -1}
              onClick={() => onChange(t.id)}
            >
              {t.label}
              {count != null && <span className="stcnt" aria-hidden="true">{count}</span>}
            </button>
          );
        })}
      </div>
    </div>
  );
}
