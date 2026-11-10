import { Fragment, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { Dictation, DictationStyle, ModelKey } from "../api/types";
import { copyText } from "../lib/clipboard";
import {
  appOf,
  clientName,
  codeWords,
  copyTextOf,
  defaultRetxModel,
  dictationErrorText,
  errorCode,
  isBusy,
  isRtl,
  modeOf,
  secOf,
  statusOf,
  stepsOf,
  takeLine,
  textRowsOf,
  toneMetaOf,
  whenOf,
  type RetxChoice,
  type StepView,
} from "../lib/dictations";
import { hrefFor } from "../lib/router";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { Icon, type IconName } from "./Icons";

/** How long a Copy button says `Copied` (spec §2: 2 s). */
export const COPIED_MS = 2000;

/** What every row needs from the page (one object, so a row re-renders only when its own take changes). */
export interface EntryCtx {
  /** The console runs on a Mac (`⌘V` in the copy hint). */
  mac: boolean;
  /** `audio deleted after 7 days` — the Retention words. */
  audioNote: string;
  /** The local models a take can be re-transcribed on, with the reason a model can't. */
  choices: (d: Dictation) => RetxChoice[];
  /** The dictation clean-up style when clean-up is on (the "Clean up again" tick); null = clean-up is off. */
  cleanupStyle: DictationStyle | null;
  /** Where a re-transcribe runs: `This Mac`. */
  workerName: string;
  now: Date;
}

const STEP_ICON: Record<Exclude<StepView["tone"], "off">, IconName> = { ok: "check", warn: "alert", bad: "x", busy: "restart" };

function Steps({ list, long = false }: { list: StepView[]; long?: boolean }) {
  if (!list.length) return null;
  return (
    <ul className={`dk-steps${long ? " long" : ""}`} aria-label="Steps">
      {list.map((s) => (
        <li key={s.key} className={`dk-st ${s.tone}`}>
          {/* #73: Off is the owner's choice — a muted dash, never a warning */}
          {s.tone === "off" ? <span className="dk-dash" aria-hidden="true">–</span> : <Icon name={STEP_ICON[s.tone]} />}
          <b>{s.word}</b>
          {s.detail && <span>{s.detail}</span>}
        </li>
      ))}
    </ul>
  );
}

const STYLES: readonly DictationStyle[] = ["light", "standard", "formal", "casual", "plain", "auto"];
const STYLE_LABEL: Record<DictationStyle, string> = { light: "light", standard: "standard", formal: "formal", casual: "casual", plain: "plain", auto: "Per app" };
const asStyle = (s: string | null | undefined): DictationStyle | null => (s && (STYLES as readonly string[]).includes(s) ? (s as DictationStyle) : null);

/**
 * #72 (spec §2): one dictation take. The text comes first (a real button that opens the details in place), then
 * app · client · mode · duration, the step strip, one status word + reason, Copy (→ `Copied` for 2 s) and `⋯`.
 * The details hold each text with its own Copy, the long steps, the take line and the actions; Re-transcribe… opens
 * an inline row (no modal), Delete an inline confirm.
 */
export function DictationEntry({
  d,
  open,
  onToggle,
  onUpdate,
  onDeleted,
  ctx,
}: {
  d: Dictation;
  open: boolean;
  onToggle: (open: boolean) => void;
  onUpdate: (d: Dictation) => void;
  onDeleted: (id: string) => void;
  ctx: EntryCtx;
}) {
  const uid = useId();
  const detId = `dk-det-${uid}`;
  const st = statusOf(d, { mac: ctx.mac });
  const text = copyTextOf(d);
  const busy = isBusy(d);
  const steps = stepsOf(d);
  const [copied, setCopied] = useState<string | null>(null);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [retx, setRetx] = useState(false);
  const choices = ctx.choices(d);
  const [model, setModel] = useState<ModelKey>(() => defaultRetxModel(choices));
  const [cleanAgain, setCleanAgain] = useState(true);
  const [work, setWork] = useState<"retx" | "clean" | "delete" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [confirmDel, setConfirmDel] = useState(false);
  const m = useProviderMenu();
  const delBtn = useRef<HTMLButtonElement>(null);
  const retxBtn = useRef<HTMLButtonElement>(null);
  const modelSel = useRef<HTMLSelectElement>(null);

  useEffect(() => () => clearTimeout(copyTimer.current), []);
  // The model list arrives after the first render (workers / health): keep the pick valid, Large-v3 first.
  const choiceKey = choices.map((c) => `${c.key}:${c.why ?? ""}`).join("|");
  useEffect(() => {
    setModel((cur) => (choices.some((c) => c.key === cur && !c.why) ? cur : defaultRetxModel(choices)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [choiceKey]);
  useEffect(() => {
    if (retx) modelSel.current?.focus();
  }, [retx]);

  // #73: a take cleaned with Per app re-resolves from its app with the current rules (the server keeps `auto` when no
  // style is sent); a resolved Off is never replayed as a style.
  const lastAuto = !!d.steps?.cleanup?.auto || (d.steps?.cleanup?.tone != null && d.steps.cleanup.tone.source !== "explicit");
  const lastStyle = asStyle(d.steps?.cleanup?.style) ?? ctx.cleanupStyle ?? "light";
  // the "Clean up again" tick: the app's current style, else how this take was cleaned (Per app stays Per app)
  const cleanStyle: DictationStyle | null =
    ctx.cleanupStyle ?? (lastAuto ? "auto" : d.steps?.cleanup?.status === "ok" ? asStyle(d.steps.cleanup.style) ?? "light" : null);
  const noAudio = !d.audio_available;

  async function copy(key: string, value: string | null) {
    if (!value) return;
    const ok = await copyText(value);
    if (!ok) {
      setErr("Couldn't copy — select the text and copy it by hand.");
      return;
    }
    setErr(null);
    setCopied(key);
    clearTimeout(copyTimer.current);
    copyTimer.current = setTimeout(() => setCopied(null), COPIED_MS);
  }

  function openRetx() {
    onToggle(true);
    setConfirmDel(false);
    setErr(null);
    setRetx(true);
  }

  async function retranscribe() {
    const choice = choices.find((c) => c.key === model);
    if (!choice || choice.why || work) return;
    setWork("retx");
    setErr(null);
    try {
      const next = await api.retranscribeDictation(d.id, { model, cleanup: !!cleanStyle && cleanAgain, ...(cleanStyle && cleanAgain ? { style: cleanStyle } : {}) });
      setRetx(false);
      onUpdate(next);
      retxBtn.current?.focus();
    } catch (e) {
      setErr(dictationErrorText(errorCode(e), `Couldn't re-transcribe: ${e instanceof Error ? e.message : String(e)}`, ctx.audioNote));
    } finally {
      setWork(null);
    }
  }

  async function reclean() {
    if (!text || work) return;
    setWork("clean");
    setErr(null);
    try {
      onUpdate(await api.cleanupDictation(d.id, lastAuto ? {} : { style: lastStyle }));
    } catch (e) {
      setErr(dictationErrorText(errorCode(e), `Couldn't clean up: ${e instanceof Error ? e.message : String(e)}`));
    } finally {
      setWork(null);
    }
  }

  async function remove() {
    if (work) return;
    setWork("delete");
    setErr(null);
    try {
      await api.deleteDictation(d.id);
      onDeleted(d.id);
    } catch (e) {
      const code = errorCode(e);
      if (code === "not_found") return onDeleted(d.id);
      setWork(null);
      setConfirmDel(false);
      setErr(dictationErrorText(code, `Couldn't delete: ${e instanceof Error ? e.message : String(e)}`));
    }
  }

  const cancelDel = () => {
    setConfirmDel(false);
    delBtn.current?.focus();
  };

  const noTextWhy = (() => {
    const t = d.steps?.transcribe;
    const why = t?.code === "worker_offline" ? "the worker was offline" : t?.status === "failed" ? codeWords(t.code, t.error) : busy ? "still transcribing" : "no speech was heard";
    const audio = d.audio_sec != null ? `The ${secOf(d.audio_sec)} of audio` : "The audio";
    return `No text — ${why}. ${d.audio_available ? `${audio} is kept.` : `${audio} was deleted too.`}`;
  })();

  const meta = [appOf(d), clientName(d.client), modeOf(d), secOf(d.audio_sec)].filter(Boolean);
  // #73 phone: the step strip is hidden, so the tone word joins the meta line after the app (CSS shows it ≤700 px)
  const toneMeta = toneMetaOf(d);

  const primary = text ? (
    <button
      type="button"
      className={`btn sm${copied === "row" ? " dk-ok" : ""}`}
      aria-label={copied === "row" ? "Copied" : `Copy: ${text.slice(0, 40)}`}
      onClick={() => void copy("row", text)}
    >
      <Icon name={copied === "row" ? "check" : "copy"} />
      {copied === "row" ? "Copied" : "Copy"}
    </button>
  ) : (
    <button type="button" className="btn sm" disabled={noAudio || busy} title={noAudio ? ctx.audioNote : undefined} onClick={openRetx}>
      <Icon name="restart" />Re-transcribe
    </button>
  );

  const retxReady = !!choices.find((c) => c.key === model && !c.why);

  return (
    <li className={`dk-it${open ? " open" : ""}`} aria-busy={busy || undefined}>
      <div className="dk-when">
        <span>{whenOf(d.created_at, ctx.now)}</span>
        {/* phone: the status sits on the time line (the desktop has its own column) */}
        <span className={`schip ${st.tone}`} aria-hidden="true">{st.word}</span>
      </div>
      <div className="dk-body">
        <button
          type="button"
          className={`dk-txt${text ? "" : " none"}`}
          dir={isRtl(text) ? "rtl" : undefined}
          aria-expanded={open}
          aria-controls={open ? detId : undefined}
          onClick={() => onToggle(!open)}
        >
          {text ?? noTextWhy}
        </button>
        <div className="dk-meta">
          {meta.map((x, i) => (
            <Fragment key={i}>
              <span>{x}</span>
              {i === 0 && toneMeta && <span className="dk-mt">{toneMeta}</span>}
            </Fragment>
          ))}
          {noAudio && <span className="gone">audio deleted</span>}
        </div>
        <Steps list={steps} />
      </div>
      <div className="dk-stat">
        <span className={`schip ${st.tone}`}>{st.word}</span>
        {st.why && <small title={st.why}>{st.why}</small>}
      </div>
      <span className="dk-acts" ref={m.wrap}>
        {primary}
        <button
          ref={m.toggle}
          type="button"
          className="iconbtn"
          aria-label="More for this dictation"
          aria-haspopup="menu"
          aria-expanded={m.open}
          onClick={() => m.setOpen((o) => !o)}
        >
          <Icon name="more" />
        </button>
        {m.open && (
          <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={220}>
            <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label="More for this dictation">
              <button type="button" role="menuitem" disabled={noAudio || busy} onClick={() => { m.setOpen(false); openRetx(); }}>
                <Icon name="restart" />Re-transcribe…
              </button>
              <button type="button" role="menuitem" disabled={!text || busy || !!work} onClick={() => { m.setOpen(false); void reclean(); }}>
                <Icon name="spark" />Re-run clean-up
              </button>
              <a role="menuitem" href={hrefFor.job(d.job_id)} onClick={() => m.setOpen(false)}>
                <Icon name="note" />Open recording
              </a>
              <hr />
              <button
                type="button"
                role="menuitem"
                className="danger"
                disabled={busy}
                onClick={() => {
                  m.setOpen(false);
                  onToggle(true);
                  setRetx(false);
                  setConfirmDel(true);
                }}
              >
                <Icon name="x" />Delete
              </button>
            </div>
          </PortalMenu>
        )}
      </span>
      <span className="sr" role="status">{copied ? "Copied" : ""}</span>
      {err && !open && <p className="dk-err" role="alert">{err}</p>}
      {open && (
        <div className="dk-det" role="region" aria-label="Dictation details" id={detId}>
          <dl className="kv">
            {textRowsOf(d).map((r) => (
              <TextRowView key={r.key} label={r.label} text={r.text} pasted={r.pasted} note={r.note} copied={copied === r.key} onCopy={() => void copy(r.key, r.text)} />
            ))}
            <dt>Steps</dt>
            <dd className="block"><Steps list={stepsOf(d, true)} long /></dd>
            <dt>Take</dt>
            <dd><span className="sub">{takeLine(d, ctx.audioNote)}</span></dd>
          </dl>
          <div className="dk-dacts">
            <button
              ref={retxBtn}
              type="button"
              className="btn sm"
              disabled={noAudio || busy}
              aria-expanded={retx}
              onClick={() => (retx ? setRetx(false) : openRetx())}
            >
              <Icon name="restart" />Re-transcribe…
            </button>
            <button type="button" className="btn sm" disabled={!text || busy || !!work} onClick={() => void reclean()}>
              <Icon name="spark" />{work === "clean" ? "Cleaning…" : "Re-run clean-up"}
            </button>
            <a className="btn sm ghost" href={hrefFor.job(d.job_id)}>Open recording</a>
            {noAudio && <span className="dk-why">Re-transcribe needs the audio — {ctx.audioNote} (<a href={hrefFor.systemSection("retention")}>Storage &amp; access → Retention</a>)</span>}
            <span className="sp" />
            <button
              ref={delBtn}
              type="button"
              className="btn sm ghost danger"
              disabled={busy || work === "delete"}
              aria-expanded={confirmDel}
              onClick={() => {
                setRetx(false);
                setConfirmDel((c) => !c);
              }}
            >
              Delete
            </button>
          </div>
          {err && <p className="dk-err" role="alert">{err}</p>}
          {retx && (
            <div
              className="dk-retx"
              role="group"
              aria-label="Re-transcribe"
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  setRetx(false);
                  retxBtn.current?.focus();
                }
              }}
            >
              <label>
                Model
                <select ref={modelSel} className="sel" value={model} onChange={(e) => setModel(e.target.value as ModelKey)}>
                  {choices.map((c) => (
                    <option key={c.key} value={c.key} disabled={!!c.why}>
                      {c.why ? `${c.label} — ${c.why}` : c.label}
                    </option>
                  ))}
                </select>
              </label>
              {cleanStyle && (
                <label className="chk">
                  <input type="checkbox" checked={cleanAgain} onChange={(e) => setCleanAgain(e.target.checked)} /> Clean up again ({STYLE_LABEL[cleanStyle]})
                </label>
              )}
              <span className="dk-note">
                Runs on {ctx.workerName} from the kept audio. Nothing is pasted — the new text replaces this one, ready to copy.
              </span>
              <span className="cb">
                <button type="button" className="btn sm" onClick={() => { setRetx(false); retxBtn.current?.focus(); }}>Cancel</button>
                <button type="button" className="btn sm primary" disabled={!retxReady || work === "retx"} onClick={() => void retranscribe()}>
                  {work === "retx" ? "Starting…" : "Re-transcribe"}
                </button>
              </span>
            </div>
          )}
          {confirmDel && (
            <div
              className="confirm"
              role="alertdialog"
              aria-labelledby={`${detId}-del`}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  cancelDel();
                }
              }}
            >
              <p id={`${detId}-del`}><b>Delete this dictation?</b> Its text and audio are deleted.</p>
              <div className="cbtns">
                <button type="button" className="btn sm" autoFocus onClick={cancelDel}>Cancel</button>
                <button type="button" className="btn sm dangerfill" disabled={work === "delete"} onClick={() => void remove()}>
                  {work === "delete" ? "Deleting…" : "Delete"}
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function TextRowView({ label, text, pasted, note, copied, onCopy }: { label: string; text: string | null; pasted: boolean; note: string; copied: boolean; onCopy: () => void }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>
        <span className={`dk-t${text ? "" : " none"}`} dir={isRtl(text) ? "rtl" : undefined}>
          {text ?? note}
          {text && pasted && <span className="dk-tag">pasted</span>}
        </span>
        {text && (
          <button type="button" className={`btn sm ghost${copied ? " dk-ok" : ""}`} aria-label={copied ? `${label}: copied` : `Copy ${label}`} onClick={onCopy}>
            <Icon name={copied ? "check" : "copy"} />
            {copied ? "Copied" : "Copy"}
          </button>
        )}
      </dd>
    </>
  );
}
