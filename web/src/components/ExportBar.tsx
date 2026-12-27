import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, urls } from "../api/client";
import { upsertJob, useStore } from "../api/store";
import type { DocFile, JobDetail, Provider, Segment } from "../api/types";
import { copyText } from "../lib/clipboard";
import { fmtChip, relTime, transcriptText, transcriptWithTimestamps } from "../lib/format";
import { cleanupFraction, cleanupProgress, cleanupRisk } from "../lib/cleanup";
import { CleanupNoteBar, type CleanupController } from "./Cleanup";
import { useNow } from "../lib/useNow";
import { supportsCallAudio } from "../lib/recorder";
import { Speaker } from "./Recorder";
import { ViewToggle, type TranscriptView } from "./Transcript";
import { TextModelPickButton } from "./TextModelPick";
import { defaultProvider, initials, usable } from "../lib/providers";
import { hrefFor } from "../lib/router";
import { Icon } from "./Icons";

export function CopyButton({ text, label, icon = true, className = "btn sm", ariaLabel }: { text: string | (() => string); label: string; icon?: boolean; className?: string; ariaLabel?: string }) {
  const [state, setState] = useState<"idle" | "ok" | "fail">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const t = setTimeout(() => setState("idle"), 1600);
    return () => clearTimeout(t);
  }, [state]);
  return (
    <button
      type="button"
      className={className}
      aria-label={ariaLabel}
      onClick={async () => setState((await copyText(typeof text === "function" ? text() : text)) ? "ok" : "fail")}
    >
      {icon && <Icon name={state === "ok" ? "check" : "copy"} />}
      {state === "ok" ? "Copied" : state === "fail" ? "Copy failed" : label}
      <span className="sr" aria-live="polite">{state === "ok" ? "Copied to clipboard" : ""}</span>
    </button>
  );
}

/** Open/close + keyboard handling shared by the Generate split menu and Regenerate (change 13). */
export function useProviderMenu() {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    menu.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    // The menu may live in a portal, so "outside" means outside both the trigger and the menu.
    const onDoc = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && !menu.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);
  const onMenuKey = (e: React.KeyboardEvent) => {
    const items = [...(menu.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? [])];
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") {
      setOpen(false);
      toggle.current?.focus();
    } else if (e.key === "ArrowDown") items[(i + 1) % items.length]?.focus();
    else if (e.key === "ArrowUp") items[(i - 1 + items.length) % items.length]?.focus();
    else if (e.key === "Tab") {
      // Review S1: back on the toggle first, so the browser's own Tab moves on from there (not from the page end).
      toggle.current?.focus({ preventScroll: true });
      setOpen(false);
      return;
    } else return;
    e.preventDefault();
  };
  return { open, setOpen, wrap, menu, toggle, onMenuKey };
}

function ProviderMenu({ m, list, title, disabled, onPick, className = "menu up" }: { m: ReturnType<typeof useProviderMenu>; list: Provider[]; title: string; disabled: boolean; onPick: (p: Provider) => void; className?: string }) {
  return (
    <div className={className} role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label={title}>
      {list.length > 0 && <div className="mh micro">{title}</div>}
      {list.map((p) => (
        <button
          key={p.id}
          type="button"
          role="menuitem"
          disabled={disabled}
          onClick={() => {
            m.setOpen(false);
            onPick(p);
          }}
        >
          <span className="pic sm">{initials(p)}</span>
          {p.label}
          {p.is_default && <span className="sub">default</span>}
          {!p.is_default && p.last_test && !p.last_test.ok && <span className="sub">last test failed</span>}
        </button>
      ))}
      {list.length > 0 && <hr />}
      <a role="menuitem" href={hrefFor.systemTab("docs")} onClick={() => m.setOpen(false)}>
        Manage providers…
      </a>
    </div>
  );
}

/**
 * Fixed-position portal under the trigger, so the sticky actions bar (and its sideways scroller on phone)
 * can't clip the menu. It follows the trigger while scrolling and closes once the trigger leaves the screen.
 * BUG-13: rendered on `document.body`, it also sits above every table row (a row's own stacking context can't
 * cover it). When there is no room below the trigger it opens upwards instead.
 * `width` (default 280, never wider than the screen less 16 px) and `align` ("end" = right edges line up,
 * "start" = left edges) let a wider picker reuse it (the GPU sharing Protected list).
 */
export function PortalMenu({ anchor, onClose, children, width = 280, align = "end", className }: { anchor: React.RefObject<HTMLElement | null>; onClose: () => void; children: ReactNode; width?: number; align?: "start" | "end"; className?: string }) {
  const [pos, setPos] = useState<{ top: number; left: number; w: number } | null>(null);
  const host = useRef<HTMLDivElement>(null);
  const place = useRef<() => void>(() => {});
  place.current = () => {
    const r = anchor.current?.getBoundingClientRect();
    if (!r) return;
    // Follow the trigger (page scroll, the sideways actions row, resize); close once it's off screen.
    if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) return onClose();
    const w = Math.min(width, window.innerWidth - 16);
    const x = align === "start" ? r.left : r.right - w;
    const left = Math.max(8, Math.min(x, window.innerWidth - w - 8));
    // Measured once it has rendered: open upwards when it would run off the bottom and fits above.
    const h = host.current?.offsetHeight ?? 0;
    let top = r.bottom + 6;
    if (h && top + h > window.innerHeight - 8 && r.top - 6 - h >= 8) top = r.top - 6 - h;
    setPos((p) => (p && p.top === top && p.left === left && p.w === w ? p : { top, left, w }));
  };
  useLayoutEffect(() => {
    const f = () => place.current();
    f();
    window.addEventListener("resize", f);
    document.addEventListener("scroll", f, true);
    return () => {
      window.removeEventListener("resize", f);
      document.removeEventListener("scroll", f, true);
    };
  }, [anchor]);
  const shown = !!pos;
  // Once the content has a height, place it again (it may need to open upwards) — and again whenever that height
  // changes (review W2: a filter that shrinks an upward panel must not leave it floating away from the trigger).
  useLayoutEffect(() => {
    if (!shown) return;
    place.current();
    const el = host.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => place.current());
    ro.observe(el);
    return () => ro.disconnect();
  }, [shown]);
  // Content mounts one render after open (once positioned): move focus into the menu then.
  useEffect(() => {
    if (shown) host.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus({ preventScroll: true });
  }, [shown]);
  if (!pos) return null;
  return createPortal(
    <div className={className ? `pmenu-host ${className}` : "pmenu-host"} ref={host} style={{ top: pos.top, left: pos.left, width: pos.w }}>
      {children}
    </div>,
    document.body,
  );
}

const NO_SPEECH_WHY = "No speech in this recording — nothing to copy, download or summarise.";

/** "Generate documents · <default>" + ▾ menu of other keyed providers + "Manage providers…" */
function GenerateSplit({ disabled, busy, onGenerate, regenerate = false, whyId }: { disabled: boolean; busy: boolean; onGenerate: (p?: Provider) => void; regenerate?: boolean; whyId?: string }) {
  const providers = useStore((s) => s.providers);
  const def = defaultProvider(providers);
  const others = (providers ?? []).filter((p) => usable(p) && p.id !== def?.id);
  const m = useProviderMenu();
  return (
    <span className="split soft" ref={m.wrap}>
      {/* Phone pass (2 Nov): both halves share one state — a disabled main half never sits beside a live ▾. */}
      {/* With a reason (`whyId`) both halves stay focusable: aria-disabled + aria-describedby, clicks ignored. */}
      <button type="button" className="btn sm" disabled={whyId ? undefined : disabled || busy} aria-disabled={whyId ? true : undefined} aria-describedby={whyId} onClick={() => !whyId && onGenerate(def ?? undefined)}>
        {busy ? <span className="spin" aria-hidden="true" /> : <Icon name="doc" />}
        {(regenerate ? "Regenerate" : "Generate") + (def ? ` · ${def.label}` : " documents")}
      </button>
      <button ref={m.toggle} type="button" className="btn sm" aria-label="Choose provider" aria-haspopup="menu" aria-expanded={m.open} disabled={whyId ? undefined : disabled} aria-disabled={whyId ? true : undefined} aria-describedby={whyId} onClick={() => !whyId && m.setOpen((o) => !o)}>
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {m.open && (
        <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)}>
          <ProviderMenu m={m} list={others} title="Generate with" disabled={disabled || busy} onPick={onGenerate} className="menu pmenu" />
        </PortalMenu>
      )}
    </span>
  );
}

function folderOf(files: DocFile[]): string | null {
  const p = files[0]?.host_path;
  if (!p) return null;
  const i = p.lastIndexOf("/");
  return i > 0 ? p.slice(0, i + 1) : p;
}

/** "/Users/<me>/Downloads/…" → "~/Downloads/…" */
export const tildePath = (p: string) => p.replace(/^\/Users\/[^/]+/, "~").replace(/^\/home\/[^/]+/, "~");

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/**
 * Fallback document title until DocFile.title ships: the file name without extension, type suffix or language tag;
 * a YYYY-MM-DD date becomes "· 21 Oct 2026".
 */
export function prettyDocName(file: string): string {
  let s = file.replace(/\.(html|pdf)$/i, "");
  s = s.replace(/[-_](System[-_]Requirements|Meeting[-_]Notes(?:[-_]and[-_]Requirements)?|Translation|EN)$/i, "");
  s = s.replace(/^(Meeting[-_]Notes|System[-_]Requirements)[-_](\d{4}-\d{2}-\d{2})[-_]/i, "$2-");
  let date = "";
  s = s.replace(/[-_ ]?(\d{4})-(\d{2})-(\d{2})/, (_m, y, mo, d) => {
    date = `${Number(d)} ${MONTHS[Number(mo) - 1] ?? mo} ${y}`;
    return "";
  });
  s = s.replace(/[-_]+/g, " ").trim();
  return [s, date].filter(Boolean).join(" · ") || file;
}

/** 10c: Document A is labelled by the detected meeting type. */
export function docLabel(kind: DocFile["kind"], docType?: string | null): string {
  if (kind === "translation") return "English translation";
  if (docType === "notes") return "Meeting notes";
  if (docType === "mixed") return "Meeting notes + requirements";
  return "System requirements";
}

type DocLang = NonNullable<DocFile["lang"]>;
interface DocGroup {
  kind: DocFile["kind"];
  lang: DocLang;
  html?: DocFile;
  pdf?: DocFile;
  title: string;
  file: string;
}
export function groupDocs(files: DocFile[]): DocGroup[] {
  const by = new Map<string, DocGroup>();
  for (const f of files) {
    const lang = f.lang ?? "en";
    const k = `${f.kind}:${lang}`;
    const g = by.get(k) ?? { kind: f.kind, lang, title: "", file: f.name };
    g[f.format] = f;
    if (f.title && !g.title) g.title = f.title;
    if (f.format === "html") g.file = f.name;
    by.set(k, g);
  }
  const order = { srs: 0, translation: 1, en: 0, ar: 2 } as Record<string, number>;
  const rank = (g: DocGroup) => (order[g.lang] ?? 9) + (order[g.kind] ?? 9);
  return [...by.values()]
    .map((g) => ({ ...g, title: g.title || prettyDocName(g.file) }))
    .sort((a, b) => rank(a) - rank(b));
}

const TRANSLATE_PATH = "M4 5h8M8 3v2m2.5 0C9.6 9 7.6 11.6 5 13m2-4c1 1.8 2.6 3.2 4.5 4M13 21l4-10 4 10m-6.8-3.5h5.6";
const OPEN_PATH = "M14 4h6v6m0-6-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5";
const Svg = ({ d, size = 14 }: { d: string; size?: number }) => (
  <svg className="i" viewBox="0 0 24 24" style={{ width: size, height: size }} aria-hidden="true"><path d={d} /></svg>
);

function DocCard({ g, docType }: { g: DocGroup; docType?: string | null }) {
  const tr = g.kind === "translation";
  const label = docLabel(g.kind, docType);
  return (
    <div className={`dcard ${tr ? "tr" : "rq"}`}>
      <div className="dico" aria-hidden="true">{tr ? <Svg d={TRANSLATE_PATH} size={18} /> : <Icon name="doc" size={18} />}</div>
      <div className="dtxt">
        <div className="dlab">{label} <span className="nt-chip" lang={g.lang} title={g.lang === "ar" ? "Arabic" : "English"}>{g.lang.toUpperCase()}</span></div>
        <div className="dtit" title={g.file}>{g.title}</div>
      </div>
      <div className="dact">
        {g.html && (
          <a className="btn sm primary" href={g.html.url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${label} (HTML, new tab)`}>
            <Svg d={OPEN_PATH} />Open
          </a>
        )}
        {g.pdf && (
          <a className="btn sm" href={g.pdf.url} download={g.pdf.name} aria-label={`Download ${label} as PDF`}>
            <Icon name="dl" />PDF
          </a>
        )}
      </div>
    </div>
  );
}

/** Change 18: the toolbar owns Generate/Regenerate; this panel only shows the documents and their state. */
export function DocumentsPanel({ job, localError, lang = "en" }: { job: JobDetail; localError: string | null; lang?: DocLang }) {
  const d = job.documents;
  useNow(30000); // keep "2 min ago" fresh
  const by = [d?.provider_label, d?.model].filter(Boolean).join(" · ");
  const via = by ? `via ${by}` : "";
  if (localError)
    return (
      <div className="docs v2 err" role="alert">
        <div className="dhead">
          <div className="dstat"><span className="sdot bad" /><b>Documents not started.</b> <span className="muted">{localError}</span></div>
          <a className="btn sm ghost" href={hrefFor.systemTab("docs")}>Manage providers</a>
        </div>
      </div>
    );
  if (!d || d.status === "none") return null;
  if (d.status === "running")
    return (
      <div className="docs v2" aria-live="polite">
        <div className="dhead">
          <div className="dstat"><span className="spin" aria-hidden="true" /><b>{lang === "ar" ? "Generating Arabic documents…" : "Generating documents…"}</b> <span className="muted">{via ? `${via} · ` : ""}HTML and PDF, about a minute</span></div>
        </div>
      </div>
    );
  const folder = folderOf(d.files);
  const groups = groupDocs(d.files);
  const failed = d.files.filter((f) => !f.host_path);
  const reason = failed[0]?.copy_error ?? "the copy failed (see the app log)";
  // BUG-13: when only some files were copied, say which ones were not.
  const which = failed.length && failed.length < d.files.length ? ` (${failed.map((f) => f.name).join(", ")})` : "";
  const filesBlock = (
    <>
      {groups.length > 0 && <div className="dgrid">{groups.map((g) => <DocCard key={`${g.kind}:${g.lang}`} g={g} docType={d.doc_type} />)}</div>}
      {failed.length > 0 && (
        <div className="dsaved dwarn" role="alert">
          <span className="sdot bad" aria-hidden="true" />
          <div className="dmsg">
            <b>Not saved to your Downloads folder{which}.</b>
            <span className="muted">Reason: {reason}. The documents can still be opened here.</span>
          </div>
        </div>
      )}
      {folder && (
        <div className="dsaved">
          <span className="muted">Saved to</span>
          <code title={folder}>{tildePath(folder)}</code>
          <CopyButton text={folder} label="Copy path" className="btn sm ghost" />
        </div>
      )}
    </>
  );
  if (d.status === "failed")
    // QA 2026-10-21: a failed (re)generation keeps the earlier files, so keep showing them under the error.
    return (
      <div className="docs v2 err">
        <div className="dhead" role="alert">
          <div className="dstat"><span className="sdot bad" /><b>Document generation failed.</b> <span className="muted">{d.error ?? "Unknown error."}{groups.length ? " The previous documents are still available below." : ""}</span></div>
        </div>
        {filesBlock}
      </div>
    );
  const when = d.generated_at ? relTime(d.generated_at) : "";
  return (
    <div className="docs v2" aria-live="polite">
      <div className="dhead">
        <div className="dstat">
          <span className="sdot ok" /><b>Documents ready</b>
          {(when || via) && <span className="muted"> · {[when, via].filter(Boolean).join(" · ")}</span>}
        </div>
      </div>
      {filesBlock}
    </div>
  );
}

export type NewAction = "file" | "record" | "call";

/** Change 16: "Upload another" (opens the file picker) + ▾ Record / Record call, same settings as the card above.
 *  Change 52e4: one filled primary per view — on the transcript page `Record` owns it, so this is the soft split
 *  the Documents button already ships. */
export function UploadAnother({ onNew }: { onNew: (a: NewAction) => void }) {
  const m = useProviderMenu();
  const callOk = supportsCallAudio();
  const pick = (a: NewAction) => {
    m.setOpen(false);
    onNew(a);
  };
  return (
    <span className="split soft" ref={m.wrap}>
      <button type="button" className="btn sm" aria-label="Upload another" onClick={() => onNew("file")}>
        <Icon name="up" /><span className="lbl">Upload another</span>
      </button>
      <button ref={m.toggle} type="button" className="btn sm" aria-label="Record instead" aria-haspopup="menu" aria-expanded={m.open} onClick={() => m.setOpen((o) => !o)}>
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {m.open && (
        <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)}>
          <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label="Record instead">
            <button type="button" role="menuitem" onClick={() => pick("record")}>
              <Icon name="mic" />Record<span className="sub">mic only</span>
            </button>
            <button type="button" role="menuitem" onClick={() => pick("call")} disabled={!callOk} title={callOk ? undefined : "Call audio needs Chrome or Brave"}>
              <Speaker />Record call<span className="sub">{callOk ? "mic + call audio" : "needs Chrome or Brave"}</span>
            </button>
          </div>
        </PortalMenu>
      )}
    </span>
  );
}

export interface MenuItem {
  key: string;
  label: ReactNode;
  onSelect?: () => void;
  href?: string;
  download?: boolean | string;
  /** Change 38: a right-hand note on the row ("cleaned"). */
  sub?: string;
  /** A destructive row (Remove clean-up). */
  danger?: boolean;
  /** Listed but not selectable yet (the run log before its read lands). */
  disabled?: boolean;
}

/** Change 18: one button + portal menu (keyboard: ↑↓ Esc Tab), used for Copy ▾ and Download ▾. */
export function MenuButton({ icon, label, title, items, disabled, chevron = true, ariaLabel, header, whyId }: { icon: ReactNode; label: ReactNode; title: string; items: MenuItem[]; disabled?: boolean; chevron?: boolean; ariaLabel?: string; header?: ReactNode; whyId?: string }) {
  const m = useProviderMenu();
  // Review (2 Nov): with a reason (`whyId`) the button stays focusable — aria-disabled + aria-describedby, the
  // click ignored — so keyboard and screen-reader users reach it and hear why (the IdleBlock pattern).
  const off = !!whyId;
  return (
    <span className="mbtn" ref={m.wrap}>
      <button ref={m.toggle} type="button" className="btn sm" aria-haspopup="menu" aria-expanded={m.open} aria-label={ariaLabel} disabled={off ? undefined : disabled} aria-disabled={off || undefined} aria-describedby={whyId} onClick={() => !off && m.setOpen((o) => !o)}>
        {icon}
        {label}
        {chevron && <svg className="i chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>}
      </button>
      {m.open && (
        <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)}>
          <div className="menu pmenu tbmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label={title}>
            {header}
            {items.map((it) =>
              it.href ? (
                <a
                  key={it.key}
                  role="menuitem"
                  className={it.danger ? "danger" : undefined}
                  href={it.disabled ? undefined : it.href}
                  aria-disabled={it.disabled || undefined}
                  download={it.download}
                  onClick={(e) => {
                    if (it.disabled) {
                      e.preventDefault();
                      return;
                    }
                    m.setOpen(false);
                  }}
                >
                  {it.label}
                  {it.sub && <span className="sub">{it.sub}</span>}
                </a>
              ) : (
                <button
                  key={it.key}
                  type="button"
                  role="menuitem"
                  className={it.danger ? "danger" : undefined}
                  disabled={it.disabled}
                  onClick={() => {
                    m.setOpen(false);
                    it.onSelect?.();
                  }}
                >
                  {it.label}
                  {it.sub && <span className="sub">{it.sub}</span>}
                </button>
              ),
            )}
          </div>
        </PortalMenu>
      )}
    </span>
  );
}

const Ext = ({ ext, children }: { ext: string; children: ReactNode }) => (
  <>
    <code className="ext">{ext}</code>
    <span>{children}</span>
  </>
);

/**
 * Stage A1: the per-run model pick's warning, printed **verbatim** under the picker it belongs to (the job
 * page's toolbar and the pair page's Model control). Never a toast: it comes from the clean-up payload, so it
 * survives a reload, and a later run without a risk takes it away. The wrapper stays mounted so the polite
 * live region exists before a run's payload fills it in.
 */
export function CleanupRisk({ text }: { text: string | null }) {
  return (
    <div className="crisk" role="status" aria-live="polite">
      {text && (
        <p className="crisk-line">
          <Icon name="alert" />
          <span>{text}</span>
        </p>
      )}
    </div>
  );
}

export function ExportBar({ job, view, onView, marksOnly = false, onMarksOnly, onMark, cleanup, segments: shown, hidden }: { job: JobDetail; view: TranscriptView | null; onView: (v: TranscriptView) => void; marksOnly?: boolean; onMarksOnly?: (v: boolean) => void; onMark?: (t: number) => void; cleanup?: CleanupController; segments?: Segment[]; hidden?: ReactNode }) {
  const marks = job.marks ?? [];
  const [localErr, setLocalErr] = useState<string | null>(null);
  const [posting, setPosting] = useState(false);
  const [docLang, setDocLang] = useState<DocLang>("en");
  const [copied, setCopied] = useState<string | null>(null);
  const done = job.status === "done";
  // Change 39: the card passes the segments it is showing (a saved line edit is in Copy immediately,
  // without waiting for the refreshed detail).
  const segs = shown ?? job.segments ?? [];
  const docsRunning = job.documents?.status === "running";
  const hasDocs = (job.documents?.files?.length ?? 0) > 0;
  // Change 38 (D9): the switch picks the copy that is copied, exported and described. While the cleaned
  // lines are still loading, the transcript shows the original and the state line says so.
  const cleanedMode = cleanup?.mode === "cleaned";
  const shownSegs = cleanedMode && cleanup?.cleaned ? cleanup.cleaned : segs;
  const running = !!cleanup && (cleanup.busy || cleanup.cleanup?.status === "running");
  // A stale clean-up is still a stored cleaned copy: the switch and "Clean up again" keep working.
  const hasClean = !!cleanup && (cleanup.cleanup?.status === "done" || cleanup.cleanup?.status === "stale" || (cleanup.cleaned?.length ?? 0) > 0);
  const staleLines = cleanup?.cleanup?.status === "stale" ? Math.max(0, cleanup.cleanup.lines_edited) : 0;
  const stale = staleLines > 0;
  const progress = cleanup ? cleanupProgress(cleanup.cleanup) : null;
  // A finished job with no speech: nothing to copy, download or summarise (the actions say so, all alike).
  const noSpeech = done && job.segment_count === 0 && segs.length === 0;
  const whyId = `acts-why-${job.id}`;

  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(null), 1600);
    return () => clearTimeout(t);
  }, [copied]);

  async function generate(p?: Provider) {
    setLocalErr(null);
    setPosting(true);
    try {
      upsertJob(await api.documents(job.id, p?.id, docLang));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setLocalErr(e.message || "No document provider has an API key yet.");
      else setLocalErr(e instanceof Error ? e.message : String(e));
    } finally {
      setPosting(false);
    }
  }
  const copy = async (what: "text" | "ts") => {
    const ok = await copyText(what === "text" ? transcriptText(shownSegs) : transcriptWithTimestamps(shownSegs));
    setCopied(ok ? (what === "text" ? "Copied text" : "Copied with timestamps") : "Copy failed");
  };
  const dl = (f: "txt" | "srt" | "vtt" | "json", ts = false) => (done ? urls.exportFile(job.id, f, ts, cleanedMode) : undefined);

  return (
    <>
      <div
        className={`actsbar${running ? " clrun" : ""}`}
        style={running ? ({ "--clp": `${Math.round(cleanupFraction(cleanup?.cleanup ?? null) * 100)}%` } as CSSProperties) : undefined}
      >
        <div className="acts tb" role="toolbar" aria-label="Transcript actions">
          {view && (
            <>
              <span className="tgrp" role="group" aria-label="View">
                <span className="tlab" aria-hidden="true">View</span>
                <ViewToggle view={view} onChange={onView} />
                {marks.length > 0 && (
                  <MenuButton
                    icon={<span aria-hidden="true">⚑</span>}
                    label={`Marks (${marks.length})`}
                    title="Marks"
                    items={[
                      ...[...marks].sort((x, y) => x.t - y.t).map((m, i) => ({
                        key: `m${i}`,
                        label: <><code className="ext mk">⚑ {fmtChip(m.t)}</code><span className={m.note ? "" : "sub"}>{m.note || "no note"}</span></>,
                        onSelect: () => onMark?.(m.t),
                      })),
                      { key: "only", label: <span>{marksOnly ? "✓ " : ""}Show only marked moments</span>, onSelect: () => onMarksOnly?.(!marksOnly) },
                    ]}
                  />
                )}
              </span>
              <span className="tsep" aria-hidden="true" />
            </>
          )}
          {/* Hidden lines (owner, 2 Nov): a view of the original, so it sits after View. It brings its own separator. */}
          {hidden}
          {/* Change 38 (approved): the Text group between View and Transcript */}
          {cleanup && (
            <>
              {/* Change 52c: no TEXT label — the group is the clean-up control itself; Compare and Clean up
                  are tabs of this page now, not toolbar buttons. */}
              <span className="tgrp tgrp-text" role="group" aria-label="Text">
                {hasClean && !running && (
                  <>
                    <div className="seg vt cl-seg" role="group" aria-label="Which text">
                      <button type="button" aria-pressed={!cleanedMode} onClick={() => cleanup.flip("original")}>Original</button>
                      <button type="button" aria-pressed={cleanedMode} onClick={() => cleanup.flip("cleaned")}>Cleaned</button>
                    </div>
                    {/* Change 46a (A8): the pair, one click from the Cleaned side it compares against. */}
                    <a
                      className="btn sm ghost cl-pair"
                      href={hrefFor.jobTab(job.id, "cleanup")}
                      aria-label="Open side by side — cleaned and original"
                      title="Open side by side"
                    >
                      <span aria-hidden="true">↗</span>
                    </a>
                  </>
                )}
                {/*
                  Change 46c: the text model for **this run** — the same picker as the pair page's header, and
                  the same per-run choice "Generate documents" makes for its provider. It opens on the saved
                  Text model (A7) and shows the running run's own model while one is in flight.
                */}
                <TextModelPickButton value={cleanup.picker.value} label={cleanup.picker.label} onPick={cleanup.choose} disabled={running} />
                {running ? (
                  <button type="button" className="btn sm cl-btn" aria-disabled="true">
                    <span className="spin" aria-hidden="true" />
                    <span aria-live="polite">Cleaning up</span>
                    {progress && <span className="cnt">{progress.done}/{progress.total}</span>}
                  </button>
                ) : hasClean ? (
                  <MenuButton
                    icon={<Icon name="more" />}
                    label={null}
                    ariaLabel="Clean-up options"
                    title="Clean-up options"
                    chevron={false}
                    items={[
                      // Change 46a (A8): the job page's way into the cleaned-vs-original page.
                      { key: "pair", label: <><Icon name="spark" /><span>Open side by side</span></>, href: hrefFor.jobTab(job.id, "cleanup"), sub: "cleaned vs original" },
                      { key: "again", label: <><Icon name="spark" /><span>Clean up again</span></>, onSelect: () => cleanup.start() },
                      { key: "remove", label: <><Icon name="x" /><span>Remove clean-up</span></>, danger: true, onSelect: () => cleanup.remove() },
                    ]}
                  />
                ) : null}
                {cleanedMode && (
                  <>
                    <span className="clsw">Show changes</span>
                    <label className="sw2" title="Show changes">
                      <input type="checkbox" checked={cleanup.showChanges} aria-label="Show changes" onChange={(e) => cleanup.setShowChanges(e.target.checked)} />
                      <i aria-hidden="true" />
                    </label>
                  </>
                )}
              </span>
              <span className="tsep" aria-hidden="true" />
            </>
          )}
          <span className="tgrp" role="group" aria-label="Transcript">
            <span className="tlab" aria-hidden="true">Transcript</span>
            <MenuButton
              icon={<Icon name={copied && copied !== "Copy failed" ? "check" : "copy"} />}
              label={copied ?? "Copy"}
              title="Copy"
              disabled={!shownSegs.length}
              whyId={noSpeech ? whyId : undefined}
              items={[
                { key: "text", label: "Copy text", onSelect: () => copy("text") },
                { key: "ts", label: job.channels === 2 || job.speakers_list?.length ? "Copy with timestamps and speakers" : "Copy with timestamps", onSelect: () => copy("ts") },
              ]}
            />
            <span className="sr" aria-live="polite">{copied ?? ""}</span>
            <MenuButton
              icon={<Icon name="dl" />}
              label="Download"
              title="Download"
              disabled={!done || noSpeech}
              whyId={noSpeech ? whyId : undefined}
              header={
                cleanedMode ? (
                  <div className="mh">
                    <div className="micro">Cleaned text{stale ? ` · ${staleLines} line${staleLines === 1 ? "" : "s"} out of date` : ""}</div>
                    <div className="sub2">Saved as …_cleaned.txt</div>
                    <hr />
                  </div>
                ) : undefined
              }
              items={[
                { key: "txt", label: <Ext ext=".txt">plain text</Ext>, href: dl("txt"), download: true, sub: cleanedMode ? "cleaned" : undefined },
                { key: "txt-ts", label: <Ext ext=".txt">with timestamps</Ext>, href: dl("txt", true), download: true, sub: cleanedMode ? "cleaned" : undefined },
                { key: "srt", label: <Ext ext=".srt">subtitles</Ext>, href: dl("srt"), download: true, sub: cleanedMode ? "cleaned" : undefined },
                { key: "vtt", label: <Ext ext=".vtt">web subtitles</Ext>, href: dl("vtt"), download: true, sub: cleanedMode ? "cleaned" : undefined },
                { key: "json", label: <Ext ext=".json">segments</Ext>, href: dl("json"), download: true, sub: cleanedMode ? "cleaned" : undefined },
              ]}
            />
          </span>
          <span className="tgrp tgrp-docs" role="group" aria-label="Documents">
            <span className="tlab" aria-hidden="true">
              Documents{cleanedMode && <span className="clchip">· cleaned{stale ? " · out of date" : ""}</span>}
            </span>
            <span className="seg sm" role="group" aria-label="Document language" title="Document language">
              <button type="button" aria-pressed={docLang === "ar"} lang="ar" disabled={posting || docsRunning} onClick={() => setDocLang("ar")}>العربية</button>
              <button type="button" aria-pressed={docLang === "en"} disabled={posting || docsRunning} onClick={() => setDocLang("en")}>English</button>
            </span>
            <GenerateSplit disabled={!done || segs.length === 0} busy={posting || docsRunning} onGenerate={generate} regenerate={hasDocs} whyId={noSpeech ? whyId : undefined} />
          </span>
        </div>
        {/* Phone pass (2 Nov): the disabled Copy, Download and Generate say why, in one line under them. */}
        {noSpeech && <p className="acts-why" id={whyId}>{NO_SPEECH_WHY}</p>}
        {/* Stage A1: the run's own warning, directly under the picker that produced it. */}
        <CleanupRisk text={cleanupRisk(cleanup?.cleanup ?? null)} />
      </div>
      {cleanup?.note && <CleanupNoteBar note={cleanup.note} onAction={cleanup.act} pairHref={hrefFor.jobTab(job.id, "cleanup")} />}
      <DocumentsPanel job={job} localError={localErr} lang={docLang} />
    </>
  );
}
