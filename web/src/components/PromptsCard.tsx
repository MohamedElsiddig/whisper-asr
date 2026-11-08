import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { DocPrompt, PromptKind, PromptVersion } from "../api/types";
import { fmtDate } from "../lib/format";
import { SaveButton } from "./Buttons";
import { lineDiff } from "../lib/lineDiff";
import { useChange } from "../api/changes";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { RELOADED_TEXT } from "../lib/remoteDraft";

export const PROMPT_TABS: { kind: PromptKind; label: string }[] = [
  { kind: "srs", label: "Requirements / Meeting notes" },
  { kind: "translation", label: "Translation" },
];

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

function VersionsMenu({ kind, onRestored }: { kind: PromptKind; onRestored: (p: DocPrompt) => void }) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<PromptVersion[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    setList(null);
    setErr(null);
    api.promptVersions(kind).then((v) => setList(v.slice(0, 5)), (e) => setErr(errText(e)));
    const out = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        btn.current?.focus();
      }
    };
    document.addEventListener("mousedown", out);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", out);
      document.removeEventListener("keydown", esc);
    };
  }, [open, kind]);

  useEffect(() => {
    if (open && list) wrap.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
  }, [open, list]);

  return (
    <div className="vmenu" ref={wrap}>
      <button ref={btn} type="button" className="btn sm" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        Versions
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true" style={{ width: 12, height: 12 }}><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && (
        <div className="menu" role="menu" aria-label="Saved versions">
          <div className="mh micro">Last 5 saves</div>
          {err ? (
            <div className="mmsg err" role="alert">{err}</div>
          ) : !list ? (
            <div className="mmsg">Loading…</div>
          ) : !list.length ? (
            <div className="mmsg">No saved versions yet.</div>
          ) : (
            list.map((v) => (
              <button
                key={v.n}
                type="button"
                role="menuitem"
                disabled={v.is_current || busy != null}
                title={v.text.slice(0, 300)}
                onClick={async () => {
                  setBusy(v.n);
                  try {
                    onRestored(await api.restorePrompt(kind, v.n));
                    setOpen(false);
                  } catch (e) {
                    setErr(errText(e));
                  } finally {
                    setBusy(null);
                  }
                }}
              >
                <span className="mono" style={{ fontSize: 12 }}>v{v.n}</span>
                <span>{fmtDate(v.created_at)}</span>
                <span className="sub">{v.is_current ? "current" : busy === v.n ? "restoring…" : "Restore"}</span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}

/** System page › "Document prompts" (design change 10b). */
export function PromptsCard() {
  const uid = useId();
  const [prompts, setPrompts] = useState<Record<PromptKind, DocPrompt> | null>(null);
  const [drafts, setDrafts] = useState<Partial<Record<PromptKind, string>>>({});
  const [tab, setTab] = useState<PromptKind>("srs");
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "ok" | "err" | ""; text: string }>({ tone: "", text: "" });
  const [busy, setBusy] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  /** #69a: the saved text each draft was started from (a draft keeps it; Reload or Save drops it). */
  const [bases, setBases] = useState<Partial<Record<PromptKind, string>>>({});
  const load = () => {
    setLoadErr(null);
    return api.prompts().then(
      (list) => setPrompts(Object.fromEntries(list.map((p) => [p.kind, p])) as Record<PromptKind, DocPrompt>),
      (e) => setLoadErr(errText(e)),
    );
  };
  useEffect(() => void load(), []);
  // #69: instructions saved, reset or restored elsewhere. A clean tab shows the new text; a draft is kept (69a).
  useChange("prompts", () =>
    api.prompts().then(
      (list) => setPrompts(Object.fromEntries(list.map((p) => [p.kind, p])) as Record<PromptKind, DocPrompt>),
      () => undefined,
    ),
    { skipOwn: true },
  );

  const cur = prompts?.[tab];
  const draft = drafts[tab] ?? cur?.text ?? "";
  const dirty = !!cur && draft !== cur.text;
  // S7: the server now holds exactly your draft (saved elsewhere with the same text): it is no longer a draft.
  useEffect(() => {
    if (!prompts) return;
    const same = PROMPT_TABS.filter((t) => drafts[t.kind] !== undefined && drafts[t.kind] === prompts[t.kind]?.text).map((t) => t.kind);
    if (!same.length) return;
    setDrafts((d) => ({ ...d, ...Object.fromEntries(same.map((k) => [k, undefined])) }));
    setBases((b) => ({ ...b, ...Object.fromEntries(same.map((k) => [k, undefined])) }));
  }, [prompts, drafts]);
  const tabLabel = (k: PromptKind) => PROMPT_TABS.find((t) => t.kind === k)?.label ?? k;
  const clash = !!cur && dirty && bases[tab] !== undefined && bases[tab] !== cur.text;
  const reloadTab = () => {
    setDrafts((d) => ({ ...d, [tab]: undefined }));
    setBases((b) => ({ ...b, [tab]: undefined }));
    setConfirmReset(false);
    setMsg({ tone: "ok", text: RELOADED_TEXT });
  };

  const applySaved = (p: DocPrompt, text: string) => {
    setPrompts((x) => (x ? { ...x, [p.kind]: p } : x));
    setDrafts((d) => ({ ...d, [p.kind]: undefined }));
    setBases((b) => ({ ...b, [p.kind]: undefined }));
    setMsg({ tone: "ok", text });
    setConfirmReset(false);
  };

  async function run(fn: () => Promise<DocPrompt>, okText: string) {
    setBusy(true);
    setMsg({ tone: "", text: "" });
    try {
      applySaved(await fn(), okText);
    } catch (e) {
      setMsg({ tone: "err", text: errText(e) });
    } finally {
      setBusy(false);
    }
  }

  const onTabKey = (e: React.KeyboardEvent, i: number) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const n = (i + (e.key === "ArrowRight" ? 1 : -1) + PROMPT_TABS.length) % PROMPT_TABS.length;
    setTab(PROMPT_TABS[n].kind);
    tabRefs.current[n]?.focus();
  };

  return (
    <section className="card" aria-labelledby="h-prompts" id="prompts" style={{ gridColumn: "1 / -1" }}>
      <div className="ch">
        <h2 id="h-prompts">Document prompts</h2>
        <span className="note left">task instructions the providers follow</span>
      </div>
      {loadErr ? (
        <div className="hint" role="alert">Couldn't load prompts: {loadErr} <button type="button" className="btn sm" onClick={load}>Retry</button></div>
      ) : !prompts || !cur ? (
        <div className="hint" aria-busy="true">Loading prompts…</div>
      ) : (
        <>
        <ChangedElsewhere show={clash} changed={[tabLabel(tab)]} overlap={[tabLabel(tab)]} onReload={reloadTab} what={`the ${tabLabel(tab)} instructions`} />
        <div className="prompts">
          <div className="pbar-top">
            <div className="tabs" role="tablist" aria-label="Document">
              {PROMPT_TABS.map((t, i) => (
                <button
                  key={t.kind}
                  ref={(el) => {
                    tabRefs.current[i] = el;
                  }}
                  type="button"
                  role="tab"
                  id={`${uid}-t-${t.kind}`}
                  aria-selected={tab === t.kind}
                  aria-controls={`${uid}-panel`}
                  tabIndex={tab === t.kind ? 0 : -1}
                  onClick={() => {
                    setTab(t.kind);
                    setMsg({ tone: "", text: "" });
                    setConfirmReset(false);
                  }}
                  onKeyDown={(e) => onTabKey(e, i)}
                >
                  {t.label}
                  {drafts[t.kind] !== undefined && drafts[t.kind] !== prompts[t.kind]?.text && <span className="udot" aria-label="unsaved changes" />}
                </button>
              ))}
            </div>
            <span className="pstate">
              {cur.is_default ? <span className="badge wait">default</span> : <span className="badge run">modified</span>}
              {cur.updated_at && !cur.is_default && <span className="sub">saved {fmtDate(cur.updated_at)}</span>}
            </span>
          </div>
          {cur.default_changed && cur.default_text != null && (
            <div className="newdef" role="status">
              <div className="nd-row">
                <b>A new default is available</b>
                <span className="muted">Your edited instructions are in use; the built-in default was updated since you saved them.</span>
                <span className="sp" />
                <button type="button" className="btn sm" aria-expanded={showDiff} onClick={() => setShowDiff((v) => !v)}>{showDiff ? "Hide differences" : "View differences"}</button>
                <button type="button" className="btn sm primary" disabled={busy} onClick={() => run(() => api.resetPrompt(tab), "Using the new default")}>Use new default</button>
              </div>
              {showDiff && (
                <pre className="pdiff" aria-label="Differences: your text (−) vs the new default (+)">
                  {lineDiff(cur.text, cur.default_text).map((d, i) => (
                    <span key={i} className={d.t === "+" ? "add" : d.t === "-" ? "del" : "same"}>
                      {d.t} {d.line}
                      {"\n"}
                    </span>
                  ))}
                </pre>
              )}
            </div>
          )}
          <div role="tabpanel" id={`${uid}-panel`} aria-labelledby={`${uid}-t-${tab}`}>
            <label className="sr" htmlFor={`${uid}-ta`}>Task instructions for {PROMPT_TABS.find((t) => t.kind === tab)?.label}</label>
            <textarea
              id={`${uid}-ta`}
              className="ptext"
              spellCheck={false}
              value={draft}
              dir="auto"
              onChange={(e) => {
                const from = cur.text;
                setBases((b) => (b[tab] === undefined ? { ...b, [tab]: from } : b));
                setDrafts((d) => ({ ...d, [tab]: e.target.value }));
                setMsg({ tone: "", text: "" });
              }}
            />
            <details className="locked">
              <summary>Always appended (locked): output format + template</summary>
              <pre>{cur.locked_suffix}</pre>
            </details>
            {confirmReset && (
              <div className="confirm" role="alertdialog" aria-labelledby={`${uid}-rc`}>
                <p id={`${uid}-rc`}>Reset these instructions to the built-in default? Your current text stays in Versions.</p>
                <div className="cbtns">
                  <button type="button" className="btn sm" onClick={() => setConfirmReset(false)} autoFocus>Cancel</button>
                  <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => run(() => api.resetPrompt(tab), "Reset to default")}>Reset</button>
                </div>
              </div>
            )}
            <div className="fbar">
              <span className="msg">Changes apply to the next generation from every provider and to Claude Desktop via MCP.</span>
              {msg.text && <span className={`smsg ${msg.tone}`} role={msg.tone === "err" ? "alert" : "status"}>{msg.text}</span>}
              <span className="pacts2">
                <VersionsMenu kind={tab} onRestored={(p) => applySaved(p, "Version restored")} />
                <button type="button" className="btn sm" disabled={cur.is_default || busy} onClick={() => setConfirmReset(true)}>Reset to default</button>
                {dirty && <button type="button" className="btn sm ghost" onClick={() => { setDrafts((d) => ({ ...d, [tab]: undefined })); setBases((b) => ({ ...b, [tab]: undefined })); }}>Discard</button>}
                <SaveButton dirty={dirty} busy={busy} invalid={!draft.trim()} onClick={() => run(() => api.savePrompt(tab, draft), "Saved")} />
              </span>
            </div>
          </div>
        </div>
        </>
      )}
    </section>
  );
}
