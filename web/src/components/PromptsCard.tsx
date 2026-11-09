import { Fragment, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { DocPrompt, PromptKind, PromptVersion } from "../api/types";
import { fmtDate } from "../lib/format";
import { SaveButton } from "./Buttons";
import { lineDiff } from "../lib/lineDiff";
import { useChange } from "../api/changes";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { RELOADED_TEXT } from "../lib/remoteDraft";
import { SkeletonRows, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";

export const PROMPT_TABS: { kind: PromptKind; label: string }[] = [
  { kind: "srs", label: "Requirements / Meeting notes" },
  { kind: "translation", label: "Translation" },
];

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const labelOf = (k: PromptKind) => PROMPT_TABS.find((t) => t.kind === k)?.label ?? k;

/**
 * The last 5 saves. #71 ruling 4: while a prompt is open, Versions is for that prompt; in summary mode it lists
 * both kinds (one group each). Opens downwards from the card header (top right).
 */
function VersionsMenu({ kinds, onRestored }: { kinds: PromptKind[]; onRestored: (p: DocPrompt) => void }) {
  const [open, setOpen] = useState(false);
  const [lists, setLists] = useState<Partial<Record<PromptKind, PromptVersion[]>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const key = kinds.join(",");

  useEffect(() => {
    if (!open) return;
    setLists(null);
    setErr(null);
    let live = true;
    Promise.all(kinds.map((k) => api.promptVersions(k).then((v) => [k, v.slice(0, 5)] as const))).then(
      (all) => live && setLists(Object.fromEntries(all)),
      (e) => live && setErr(errText(e)),
    );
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
      live = false;
      document.removeEventListener("mousedown", out);
      document.removeEventListener("keydown", esc);
    };
  }, [open, key]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (open && lists) wrap.current?.querySelector<HTMLElement>("[role=menuitem]:not(:disabled)")?.focus();
  }, [open, lists]);

  const grouped = kinds.length > 1;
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
          ) : !lists ? (
            <div className="mmsg">Loading…</div>
          ) : (
            kinds.map((k) => {
              const list = lists[k] ?? [];
              return (
                <Fragment key={k}>
                  {grouped && <div className="mh micro pvgroup">{labelOf(k)}</div>}
                  {!list.length ? (
                    <div className="mmsg">No saved versions yet.</div>
                  ) : (
                    list.map((v) => (
                      <button
                        key={`${k}-${v.n}`}
                        type="button"
                        role="menuitem"
                        disabled={v.is_current || busy != null}
                        title={v.text.slice(0, 300)}
                        aria-label={grouped ? `${labelOf(k)} v${v.n}, ${fmtDate(v.created_at)}${v.is_current ? ", current" : ""}` : undefined}
                        onClick={async () => {
                          setBusy(`${k}-${v.n}`);
                          try {
                            onRestored(await api.restorePrompt(k, v.n));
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
                        <span className="sub">{v.is_current ? "current" : busy === `${k}-${v.n}` ? "restoring…" : "Restore"}</span>
                      </button>
                    ))
                  )}
                </Fragment>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}

/** "A new default is available" for one prompt: view the differences, or switch to the new default. */
function NewDefault({ p, busy, onUse, label }: { p: DocPrompt; busy: boolean; onUse: () => void; label?: string }) {
  const [showDiff, setShowDiff] = useState(false);
  if (!p.default_changed || p.default_text == null) return null;
  return (
    <div className="newdef" role="status">
      <div className="nd-row">
        <b>A new default is available{label ? ` · ${label}` : ""}</b>
        <span className="muted">Your edited instructions are in use; the built-in default was updated since you saved them.</span>
        <span className="sp" />
        <button type="button" className="btn sm" aria-expanded={showDiff} onClick={() => setShowDiff((v) => !v)}>{showDiff ? "Hide differences" : "View differences"}</button>
        <button type="button" className="btn sm primary" disabled={busy} onClick={onUse}>Use new default</button>
      </div>
      {showDiff && (
        <pre className="pdiff" aria-label="Differences: your text (−) vs the new default (+)">
          {lineDiff(p.text, p.default_text).map((d, i) => (
            <span key={i} className={d.t === "+" ? "add" : d.t === "-" ? "del" : "same"}>
              {d.t} {d.line}
              {"\n"}
            </span>
          ))}
        </pre>
      )}
    </div>
  );
}

/**
 * System page › "Document prompts" (design change 10b). #71-9: opens as two summary rows (state · length · Edit);
 * the editor opens only on Edit. Drafts, the unsaved dot, #69a Changed elsewhere, the new-default banner, Versions,
 * Reset and Save all stay.
 */
export function PromptsCard() {
  const uid = useId();
  const [prompts, setPrompts] = useState<Record<PromptKind, DocPrompt> | null>(null);
  const [drafts, setDrafts] = useState<Partial<Record<PromptKind, string>>>({});
  /** The prompt open in the editor; null = the summary rows. */
  const [editing, setEditing] = useState<PromptKind | null>(null);
  const [lastTab, setLastTab] = useState<PromptKind>("srs");
  const tab = editing ?? lastTab;
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "ok" | "err" | ""; text: string }>({ tone: "", text: "" });
  const [busy, setBusy] = useState(false);
  const [confirmReset, setConfirmReset] = useState<PromptKind | null>(null);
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
  // #69: instructions saved, reset or restored elsewhere. A clean prompt shows the new text; a draft is kept (69a).
  useChange("prompts", () =>
    api.prompts().then(
      (list) => setPrompts(Object.fromEntries(list.map((p) => [p.kind, p])) as Record<PromptKind, DocPrompt>),
      () => undefined,
    ),
    { skipOwn: true },
  );

  useTileReport(
    "prompts",
    prompts
      ? { tone: "off", word: PROMPT_TABS.some((t) => prompts[t.kind] && !prompts[t.kind].is_default) ? "Edited" : "Default", value: "Requirements · Translation" }
      : loadErr
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true },
  );

  const cur = prompts?.[tab];
  const draftOf = (k: PromptKind) => drafts[k] ?? prompts?.[k]?.text ?? "";
  const dirtyOf = (k: PromptKind) => !!prompts?.[k] && draftOf(k) !== prompts[k].text;
  const draft = draftOf(tab);
  const dirty = dirtyOf(tab);
  // S7: the server now holds exactly your draft (saved elsewhere with the same text): it is no longer a draft.
  useEffect(() => {
    if (!prompts) return;
    const same = PROMPT_TABS.filter((t) => drafts[t.kind] !== undefined && drafts[t.kind] === prompts[t.kind]?.text).map((t) => t.kind);
    if (!same.length) return;
    setDrafts((d) => ({ ...d, ...Object.fromEntries(same.map((k) => [k, undefined])) }));
    setBases((b) => ({ ...b, ...Object.fromEntries(same.map((k) => [k, undefined])) }));
  }, [prompts, drafts]);
  const clashOf = (k: PromptKind) => !!prompts?.[k] && dirtyOf(k) && bases[k] !== undefined && bases[k] !== prompts[k].text;
  /** The prompts the note is about: the open one, or (summary) every one with a clashing draft. */
  const clashing = (editing ? [editing] : PROMPT_TABS.map((t) => t.kind)).filter(clashOf);
  const reloadKinds = (kinds: PromptKind[]) => {
    setDrafts((d) => ({ ...d, ...Object.fromEntries(kinds.map((k) => [k, undefined])) }));
    setBases((b) => ({ ...b, ...Object.fromEntries(kinds.map((k) => [k, undefined])) }));
    setConfirmReset(null);
    setMsg({ tone: "ok", text: RELOADED_TEXT });
  };

  const applySaved = (p: DocPrompt, text: string) => {
    setPrompts((x) => (x ? { ...x, [p.kind]: p } : x));
    setDrafts((d) => ({ ...d, [p.kind]: undefined }));
    setBases((b) => ({ ...b, [p.kind]: undefined }));
    setMsg({ tone: "ok", text });
    setConfirmReset(null);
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

  const openEditor = (k: PromptKind) => {
    setEditing(k);
    setLastTab(k);
    setMsg({ tone: "", text: "" });
    setConfirmReset(null);
    setTimeout(() => document.getElementById(`${uid}-t-${k}`)?.focus(), 0);
  };
  const closeEditor = () => {
    const k = editing;
    setEditing(null);
    setMsg({ tone: "", text: "" });
    setConfirmReset(null);
    if (k) setTimeout(() => document.getElementById(`${uid}-edit-${k}`)?.focus(), 0);
  };

  const onTabKey = (e: React.KeyboardEvent, i: number) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const n = (i + (e.key === "ArrowRight" ? 1 : -1) + PROMPT_TABS.length) % PROMPT_TABS.length;
    setEditing(PROMPT_TABS[n].kind);
    setLastTab(PROMPT_TABS[n].kind);
    tabRefs.current[n]?.focus();
  };

  const resetConfirm = (k: PromptKind) => (
    <div className="confirm" role="alertdialog" aria-labelledby={`${uid}-rc-${k}`}>
      <p id={`${uid}-rc-${k}`}>Reset these instructions to the built-in default? Your current text stays in Versions.</p>
      <div className="cbtns">
        <button type="button" className="btn sm" onClick={() => setConfirmReset(null)} autoFocus>Cancel</button>
        <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => run(() => api.resetPrompt(k), "Reset to default")}>Reset</button>
      </div>
    </div>
  );
  const unsavedDot = (k: PromptKind) => (drafts[k] !== undefined && drafts[k] !== prompts?.[k]?.text ? <span className="udot" aria-label="unsaved changes" /> : null);
  const msgEl = msg.text ? <span className={`smsg ${msg.tone}`} role={msg.tone === "err" ? "alert" : "status"}>{msg.text}</span> : null;

  return (
    <section className="card" aria-labelledby="h-prompts" id="prompts" style={{ gridColumn: "1 / -1" }}>
      <div className="ch">
        <h2 id="h-prompts">Document prompts</h2>
        <span className="note left">task instructions the providers follow</span>
        {prompts && cur && (
          <span className="end">
            {!editing && msgEl}
            <VersionsMenu kinds={editing ? [editing] : PROMPT_TABS.map((t) => t.kind)} onRestored={(p) => applySaved(p, "Version restored")} />
          </span>
        )}
      </div>
      {loadErr ? (
        <SysError onRetry={() => void load()}>Couldn&apos;t load prompts: {loadErr}</SysError>
      ) : !prompts || !cur ? (
        <SkeletonRows rows={2} label="Loading prompts…" />
      ) : (
        <>
          <ChangedElsewhere
            show={clashing.length > 0}
            changed={clashing.map(labelOf)}
            overlap={clashing.map(labelOf)}
            onReload={() => reloadKinds(clashing)}
            what={clashing.length === 1 ? `the ${labelOf(clashing[0])} instructions` : "the instructions"}
          />
          {!editing ? (
            <div className="psum" role="list" aria-label="Prompts">
              {PROMPT_TABS.map((t) => {
                const p = prompts[t.kind];
                if (!p) return null;
                const state = p.is_default ? "default" : p.updated_at ? `edited ${fmtDate(p.updated_at)}` : "edited";
                return (
                  <div className="psrow" role="listitem" key={t.kind} aria-label={t.label}>
                    <div className="psline">
                      <span className="dots pstx">
                        <span><b>{t.label}</b>{unsavedDot(t.kind)}</span>
                        <span className="sub">{state}</span>
                        <span className="sub">{p.text.length.toLocaleString("en")} characters</span>
                      </span>
                      <span className="end">
                        {!p.is_default && (
                          <button type="button" className="btn sm" disabled={busy} aria-label={`Reset ${t.label} to default`} onClick={() => { setConfirmReset(t.kind); setMsg({ tone: "", text: "" }); }}>
                            Reset to default
                          </button>
                        )}
                        <button type="button" className="btn sm" id={`${uid}-edit-${t.kind}`} aria-label={`Edit ${t.label}`} onClick={() => openEditor(t.kind)}>Edit</button>
                      </span>
                    </div>
                    <NewDefault p={p} busy={busy} label={t.label} onUse={() => run(() => api.resetPrompt(t.kind), "Using the new default")} />
                    {confirmReset === t.kind && resetConfirm(t.kind)}
                  </div>
                );
              })}
            </div>
          ) : (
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
                        setEditing(t.kind);
                        setLastTab(t.kind);
                        setMsg({ tone: "", text: "" });
                        setConfirmReset(null);
                      }}
                      onKeyDown={(e) => onTabKey(e, i)}
                    >
                      {t.label}
                      {unsavedDot(t.kind)}
                    </button>
                  ))}
                </div>
                <span className="pstate">
                  {cur.is_default ? <span className="badge wait">default</span> : <span className="badge run">modified</span>}
                  {cur.updated_at && !cur.is_default && <span className="sub">saved {fmtDate(cur.updated_at)}</span>}
                  <button type="button" className="btn sm ghost" onClick={closeEditor}>Close editor</button>
                </span>
              </div>
              <NewDefault key={tab} p={cur} busy={busy} onUse={() => run(() => api.resetPrompt(tab), "Using the new default")} />
              <div role="tabpanel" id={`${uid}-panel`} aria-labelledby={`${uid}-t-${tab}`}>
                <label className="sr" htmlFor={`${uid}-ta`}>Task instructions for {labelOf(tab)}</label>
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
                {confirmReset === tab && resetConfirm(tab)}
                <div className="fbar">
                  <span className="msg">Changes apply to the next generation from every provider and to Claude Desktop via MCP.</span>
                  {msgEl}
                  <span className="pacts2">
                    <button type="button" className="btn sm" disabled={cur.is_default || busy} onClick={() => setConfirmReset(tab)}>Reset to default</button>
                    {dirty && <button type="button" className="btn sm ghost" onClick={() => { setDrafts((d) => ({ ...d, [tab]: undefined })); setBases((b) => ({ ...b, [tab]: undefined })); }}>Discard</button>}
                    <SaveButton dirty={dirty} busy={busy} invalid={!draft.trim()} onClick={() => run(() => api.savePrompt(tab, draft), "Saved")} />
                  </span>
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
