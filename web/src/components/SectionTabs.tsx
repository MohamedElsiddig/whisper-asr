import { useRef } from "react";

export interface SectionTab<T extends string> {
  id: T;
  label: string;
  /** Real number only (e.g. worker rows); falsy or 0 renders no chip. */
  count?: number | null;
  /** Change 52c: a quiet dot for a tab with something running (Clean up) — colour is never the only signal
   *  because `a11y` says it in the tab's accessible name. */
  dot?: boolean;
  /** The tab's accessible name when the visible label alone would hide state ("Clean up, running"). */
  a11y?: string;
  /**
   * Phone fit (2 Nov): a leading part of `label` that is enough on a narrow screen ("Compare" of "Compare
   * models"). The rest is wrapped in `.tlx`, which the phone CSS hides; the accessible name stays the full label.
   */
  short?: string;
}

/**
 * WAI-ARIA tabs with a roving tabindex: the strip is one Tab stop, ←/→ wrap, Home/End jump, and selection
 * follows focus. Panels live in the page (`role="tabpanel"`, `aria-labelledby`).
 * `idPrefix` keeps two strips on one document apart (the System page's `sttab-`, a transcript's `jtab-`).
 */
export function TabStrip<T extends string>({
  tabs,
  value,
  onChange,
  label,
  idPrefix = "sttab",
  panelPrefix = "stpanel",
  className = "sttabs",
}: {
  tabs: SectionTab<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  idPrefix?: string;
  panelPrefix?: string;
  className?: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const selected = tabs.some((t) => t.id === value) ? value : tabs[0]?.id;

  const move = (to: number) => {
    const next = tabs[(to + tabs.length) % tabs.length];
    if (!next) return;
    onChange(next.id);
    // The page decides where it scrolls on a tab change (the top, owner 2026-10-29); the browser's own
    // scroll-into-view on focus would otherwise leave keyboard users somewhere else than a mouse click.
    refs.current[next.id]?.focus({ preventScroll: true });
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
    <div className={className} role="tablist" aria-label={label} onKeyDown={onKeyDown}>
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
            id={`${idPrefix}-${t.id}`}
            aria-selected={on}
            aria-controls={`${panelPrefix}-${t.id}`}
            aria-label={t.a11y ?? (count != null ? `${t.label}, ${count}` : t.short ? t.label : undefined)}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.id)}
          >
            {t.short && t.label.startsWith(t.short) ? <span>{t.short}<span className="tlx">{t.label.slice(t.short.length)}</span></span> : t.label}
            {count != null && <span className="stcnt" aria-hidden="true">{count}</span>}
            {t.dot && <span className="tdot" aria-hidden="true" />}
          </button>
        );
      })}
    </div>
  );
}

/** Design change 32a (approved): the System page's section tabs, in the shipped sticky bar. */
export function SectionTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  children,
}: {
  tabs: SectionTab<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  /** Extra controls in the same bar (System's phone section picker, #71-10). */
  children?: React.ReactNode;
}) {
  return (
    <div className="stbar">
      <TabStrip tabs={tabs} value={value} onChange={onChange} label={label} />
      {children}
    </div>
  );
}
