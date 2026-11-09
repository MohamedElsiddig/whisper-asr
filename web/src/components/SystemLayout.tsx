import { createContext, Fragment, useContext, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { ChipTone } from "../lib/health";
import type { SystemTab } from "../lib/router";
import { sectionTitle, tabDef, type SystemSectionId } from "../lib/systemSections";
import { StatusChip } from "./StatusChip";

/**
 * #71-1b (layout d, approved 9 Nov): "overview + detail". Each System tab is a list of tiles (one per section:
 * state chip + one key value) and only the selected section beside it; on a phone the tiles are a 2-column grid
 * above the open section. Every section stays mounted (`hidden`), so drafts and tile reports survive switching.
 */

/** What a tile shows under its title. `word` without `tone` reads as `off`. */
export interface TileSummary {
  tone?: ChipTone;
  /** The chip word ("Ready", "3 keyed", "No keys"); omitted = no chip. */
  word?: string;
  /** The one key value under the title ("2 workers · default This Mac"). */
  value?: string;
  /** Data still loading: a fixed-height skeleton instead of the chip and value. */
  loading?: boolean;
}
/** A section's own report: a summary, or "hidden" when the section has nothing to show on this machine. */
export type TileReport = TileSummary | "hidden";

type Reports = Partial<Record<SystemSectionId, TileReport>>;
const SetCtx = createContext<((id: SystemSectionId, r: TileReport | null) => void) | null>(null);
const ReportsCtx = createContext<Reports>({});

/** Collects what the sections report about themselves; the page and its tiles read it with `useTileReports`. */
export function TileReportProvider({ children }: { children: ReactNode }) {
  const [reports, setReports] = useState<Reports>({});
  const set = useMemo(
    () => (id: SystemSectionId, r: TileReport | null) =>
      setReports((prev) => {
        const same = r === null ? !(id in prev) : JSON.stringify(prev[id]) === JSON.stringify(r);
        if (same) return prev;
        const next = { ...prev };
        if (r === null) delete next[id];
        else next[id] = r;
        return next;
      }),
    [],
  );
  return (
    <SetCtx.Provider value={set}>
      <ReportsCtx.Provider value={reports}>{children}</ReportsCtx.Provider>
    </SetCtx.Provider>
  );
}

/**
 * A section card tells its tile what to show: a summary, `null` (no report: the page's default stays), or
 * `"hidden"` (hide the tile). Re-reported only when the value changes; cleared on unmount. Without a
 * provider (the card rendered on its own, e.g. in a unit test) it does nothing.
 */
export function useTileReport(id: SystemSectionId, report: TileReport | null): void {
  const set = useContext(SetCtx);
  const key = report === null ? null : JSON.stringify(report);
  useEffect(() => {
    if (!set) return;
    set(id, key === null ? null : (JSON.parse(key) as TileReport));
  }, [set, id, key]);
  useEffect(() => () => set?.(id, null), [set, id]);
}

/** Every report so far (empty without a provider). */
export const useTileReports = (): Reports => useContext(ReportsCtx);

export interface SectionSpec {
  id: SystemSectionId;
  content: ReactNode;
  /** The page's own summary from data it already has; a section's `useTileReport` overrides it. */
  summary?: TileSummary | null;
  /** Not on this machine (e.g. Dictation on an unknown platform): no tile; the content stays mounted. */
  hidden?: boolean;
  /** The section wrapper element, for content that is portalled in (the LM Studio proxy card). */
  slotRef?: (el: HTMLDivElement | null) => void;
}

/** The tile/visibility view of a tab after the sections' own reports are applied. */
export function visibleSections(sections: SectionSpec[], reports: Reports): SystemSectionId[] {
  return sections.filter((s) => !s.hidden && reports[s.id] !== "hidden").map((s) => s.id);
}

function Tile({ id, summary, on, onSelect }: { id: SystemSectionId; summary: TileSummary | null; on: boolean; onSelect: (id: SystemSectionId) => void }) {
  const title = sectionTitle(id);
  return (
    <button type="button" className="sysd-t" aria-current={on ? "true" : undefined} aria-controls={`sysd-${id}`} onClick={() => onSelect(id)}>
      <b>
        <span className="sysd-tn">{title}</span>
        {summary?.loading ? <span className="skel sysd-sk" aria-hidden="true" /> : summary?.word ? <StatusChip tone={summary.tone ?? "off"} word={summary.word} /> : null}
      </b>
      <small>{summary?.loading ? <span className="sr">Loading…</span> : summary?.value || " "}</small>
    </button>
  );
}

/**
 * One tab's tiles + detail pane. `value` must be one of the visible sections (the page resolves it, so the URL
 * and crumb agree with what is shown). Group labels appear only on tabs with two or more visible groups.
 */
export function SectionLayout({ tab, sections, value, onSelect }: { tab: SystemTab; sections: SectionSpec[]; value: SystemSectionId; onSelect: (id: SystemSectionId) => void }) {
  const reports = useTileReports();
  const visible = new Set(visibleSections(sections, reports));
  const specs = new Map(sections.map((s) => [s.id, s]));
  const groups = tabDef(tab)
    .groups.map((g) => ({ label: g.label, ids: g.sections.map((s) => s.id).filter((id) => specs.has(id) && visible.has(id)) }))
    .filter((g) => g.ids.length > 0);
  const labelled = groups.length > 1;
  const summaryOf = (id: SystemSectionId): TileSummary | null => {
    const r = reports[id];
    if (r && r !== "hidden") return r;
    return specs.get(id)?.summary ?? null;
  };
  return (
    <div className="sysd">
      <nav className="sysd-nav" aria-label="Sections on this tab">
        {groups.map((g) => (
          <Fragment key={g.label || g.ids[0]}>
            {labelled && g.label && <div className="sysd-g">{g.label}</div>}
            {g.ids.map((id) => (
              <Tile key={id} id={id} summary={summaryOf(id)} on={id === value} onSelect={onSelect} />
            ))}
          </Fragment>
        ))}
      </nav>
      <div className="sysd-main">
        {sections.map((s) => (
          <div className="sysd-sec" id={`sysd-${s.id}`} key={s.id} ref={s.slotRef} hidden={s.id !== value}>
            {s.content}
          </div>
        ))}
      </div>
    </div>
  );
}

export interface PickerTab<T extends string> {
  id: T;
  label: string;
  /** Real number only; falsy or 0 shows no chip (same rule as the tab strip). */
  count?: number | null;
}

/**
 * #71-10 (approved 9 Nov): on a phone (≤700 px, CSS) the 5-tab strip becomes one 44 px button — "<tab> <count> ▾" —
 * that opens a list of the tabs (44 px rows, count chips, ✓ on the open one, Close). ↑/↓ move, Enter/Space pick,
 * Esc or Close shut it, and focus goes back to the button. Picking a tab is exactly a tab click (`onChange`).
 * The tab strip stays in the DOM (hidden by CSS on a phone), so the panels' `aria-labelledby` still resolves.
 * Not the rejected #51a B/C strips: one button, one list.
 */
export function SystemSectionPicker<T extends string>({ tabs, value, onChange, label = "System sections" }: { tabs: PickerTab<T>[]; value: T; onChange: (id: T) => void; label?: string }) {
  const uid = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const btn = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const cur = tabs.find((t) => t.id === value) ?? tabs[0];
  const chip = (n?: number | null) => (n && n > 0 ? n : null);
  const curCount = chip(cur?.count);

  const close = (focusButton: boolean) => {
    setOpen(false);
    if (focusButton) btn.current?.focus({ preventScroll: true });
  };
  const show = () => {
    setActive(Math.max(0, tabs.findIndex((t) => t.id === value)));
    setOpen(true);
  };
  const pick = (id: T) => {
    close(true);
    onChange(id);
  };

  // The list takes focus when it opens; a press outside closes it without moving focus.
  useEffect(() => {
    if (!open) return;
    list.current?.focus({ preventScroll: true });
    const away = (e: PointerEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const onListKey = (e: KeyboardEvent<HTMLUListElement>) => {
    if (e.key === "ArrowDown") setActive((i) => Math.min(tabs.length - 1, i + 1));
    else if (e.key === "ArrowUp") setActive((i) => Math.max(0, i - 1));
    else if (e.key === "Home") setActive(0);
    else if (e.key === "End") setActive(tabs.length - 1);
    else if (e.key === "Enter" || e.key === " ") {
      const t = tabs[active];
      if (t) pick(t.id);
    } else if (e.key === "Escape") close(true);
    else if (e.key === "Tab") {
      setOpen(false);
      return;
    } else return;
    e.preventDefault();
    e.stopPropagation();
  };
  const onButtonKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      show();
    }
  };

  return (
    <div className="syspick" ref={wrap}>
      <button
        ref={btn}
        type="button"
        className="syspick-b"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? `${uid}-l` : undefined}
        aria-label={`${label}: ${cur?.label ?? ""}${curCount != null ? `, ${curCount}` : ""}`}
        onClick={() => (open ? close(false) : show())}
        onKeyDown={onButtonKey}
      >
        <span className="syspick-l">{cur?.label}</span>
        {curCount != null && <span className="stcnt" aria-hidden="true">{curCount}</span>}
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && (
        <div className="syspick-pop">
          <div className="syspick-h">
            <span id={`${uid}-h`}>{label}</span>
            <button type="button" className="btn sm ghost" onClick={() => close(true)}>Close</button>
          </div>
          <ul
            ref={list}
            id={`${uid}-l`}
            role="listbox"
            tabIndex={-1}
            aria-labelledby={`${uid}-h`}
            aria-activedescendant={`${uid}-o${active}`}
            onKeyDown={onListKey}
          >
            {tabs.map((t, i) => {
              const on = t.id === cur?.id;
              const n = chip(t.count);
              return (
                <li
                  key={t.id}
                  id={`${uid}-o${i}`}
                  role="option"
                  aria-selected={on}
                  aria-label={n != null ? `${t.label}, ${n}` : undefined}
                  className={`syspick-o${i === active ? " act" : ""}`}
                  onPointerMove={() => setActive(i)}
                  onClick={() => pick(t.id)}
                >
                  <span className="syspick-ck" aria-hidden="true">{on ? "✓" : ""}</span>
                  <span className="syspick-l">{t.label}</span>
                  {n != null && <span className="stcnt" aria-hidden="true">{n}</span>}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
