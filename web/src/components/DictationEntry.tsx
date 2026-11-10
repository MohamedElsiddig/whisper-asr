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
  editErrorText,
  errorCode,
  instructionOf,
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
  withEditing,
  type RetxChoice,
  type StepView,
  type TextRow,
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
  const isEdit = d.mode === "edit";
  const [work, setWork] = useState<"retx" | "clean" | "edit" | "delete" | null>(null);
  // #74 §3.4 Re-running: the take reads "Editing" while the console's Re-run edit is out; the old result stays.
  const shown = work === "edit" ? withEditing(d) : d;
  const st = statusOf(shown, { mac: ctx.mac });
  const text = copyTextOf(d);
  const busy = isBusy(d) || work === "edit";
  const steps = stepsOf(shown);
  const instruction = instructionOf(d);
  const [copied, setCopied] = useState<string | null>(null);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [retx, setRetx] = useState(false);
  const choices = ctx.choices(d);
  const [model, setModel] = useState<ModelKey>(() => defaultRetxModel(choices));
  const [cleanAgain, setCleanAgain] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  /** #74 Re-run edit…: the inline row and its (editable) instruction. */
  const [reedit, setReedit] = useState(false);
  const [instr, setInstr] = useState("");
  const [confirmDel, setConfirmDel] = useState(false);
  const m = useProviderMenu();
  const delBtn = useRef<HTMLButtonElement>(null);
  const retxBtn = useRef<HTMLButtonElement>(null);
  const modelSel = useRef<HTMLSelectElement>(null);
  const reeditBtn = useRef<HTMLButtonElement>(null);
  const instrBox = useRef<HTMLInputElement>(null);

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
  useEffect(() => {
    if (reedit) instrBox.current?.focus();
  }, [reedit]);
  // After a re-run lands the button is enabled again only once `work` clears: focus it then, not before.
  const focusReedit = useRef(false);
  useEffect(() => {
    if (work === null && focusReedit.current) {
      focusReedit.current = false;
      reeditBtn.current?.focus();
    }
  }, [work]);

  // #73: a take cleaned with Per app re-resolves from its app with the current rules (the server keeps `auto` when no
  // style is sent); a resolved Off is never replayed as a style.
  const lastAuto = !!d.steps?.cleanup?.auto || (d.steps?.cleanup?.tone != null && d.steps.cleanup.tone.source !== "explicit");
  const lastStyle = asStyle(d.steps?.cleanup?.style) ?? ctx.cleanupStyle ?? "light";
  // the "Clean up again" tick: the app's current style, else how this take was cleaned (Per app stays Per app)
  // #74: an edit entry has nothing to clean up (the backend answers 409 mode_unsupported) — no tick, no Re-run clean-up.
  const cleanStyle: DictationStyle | null = isEdit
    ? null
    : ctx.cleanupStyle ?? (lastAuto ? "auto" : d.steps?.cleanup?.status === "ok" ? asStyle(d.steps.cleanup.style) ?? "light" : null);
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
    setReedit(false);
    setErr(null);
    setRetx(true);
  }

  function openReedit() {
    onToggle(true);
    setConfirmDel(false);
    setRetx(false);
    setErr(null);
    setInstr(instruction ?? "");
    setReedit(true);
  }

  const closeReedit = () => {
    setReedit(false);
    reeditBtn.current?.focus();
  };

  /** #74: re-run the edit on the stored original with the (edited) instruction — copy only, nothing is pasted. */
  async function rerunEdit() {
    const v = instr.trim();
    if (!v || work) return;
    setWork("edit");
    setErr(null);
    try {
      const next = await api.rerunEdit(d.id, { instruction: v });
      setReedit(false);
      onUpdate(next);
      focusReedit.current = true;
    } catch (e) {
      setErr(editErrorText(errorCode(e), `Couldn't re-run the edit: ${e instanceof Error ? e.message : String(e)}`));
    } finally {
      setWork(null);
    }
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

  const meta = [appOf(d), clientName(d.client), modeOf(shown), secOf(d.audio_sec)].filter(Boolean);
  const noOriginal = isEdit && !d.text?.original;
  const noTextModel = isEdit && d.steps?.edit?.code === "no_text_model";
  const rowCopyLabel = isEdit ? (d.text?.edited && d.steps?.edit?.status === "ok" ? "Copy the result" : "Copy the original") : null;
  // #73 phone: the step strip is hidden, so the tone word joins the meta line after the app (CSS shows it ≤700 px)
  const toneMeta = toneMetaOf(d);

  const primary = text ? (
    <button
      type="button"
      className={`btn sm${copied === "row" ? " dk-ok" : ""}`}
      aria-label={copied === "row" ? "Copied" : rowCopyLabel ?? `Copy: ${text.slice(0, 40)}`}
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
          {/* #74-1 A: an edit is marked by its instruction, first on the meta line (the pencil is decoration) */}
          {isEdit && instruction && (
            <span className="ins"><Icon name="pencil" />“{instruction}”</span>
          )}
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
              {isEdit && (
                <button type="button" role="menuitem" disabled={busy || noOriginal} onClick={() => { m.setOpen(false); openReedit(); }}>
                  <Icon name="pencil" />Re-run edit…
                </button>
              )}
              <button type="button" role="menuitem" disabled={noAudio || busy} onClick={() => { m.setOpen(false); openRetx(); }}>
                <Icon name="restart" />{isEdit ? "Re-transcribe instruction…" : "Re-transcribe…"}
              </button>
              {!isEdit && (
                <button type="button" role="menuitem" disabled={!text || busy || !!work} onClick={() => { m.setOpen(false); void reclean(); }}>
                  <Icon name="spark" />Re-run clean-up
                </button>
              )}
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
                  setReedit(false);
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
            {textRowsOf(shown).map((r) => (
              <TextRowView key={r.key} row={r} copied={copied === r.key} onCopy={() => void copy(r.key, r.text)} />
            ))}
            <dt>Steps</dt>
            <dd className="block"><Steps list={stepsOf(shown, true)} long /></dd>
            <dt>Take</dt>
            <dd><span className="sub">{takeLine(d, ctx.audioNote)}</span></dd>
          </dl>
          <div className="dk-dacts">
            {isEdit && (
              <button
                ref={reeditBtn}
                type="button"
                className="btn sm"
                disabled={busy || noOriginal}
                aria-expanded={reedit}
                onClick={() => (reedit ? closeReedit() : openReedit())}
              >
                <Icon name="pencil" />{work === "edit" ? "Editing…" : "Re-run edit…"}
              </button>
            )}
            <button
              ref={retxBtn}
              type="button"
              className="btn sm"
              disabled={noAudio || busy}
              aria-expanded={retx}
              onClick={() => (retx ? setRetx(false) : openRetx())}
            >
              <Icon name="restart" />{isEdit ? "Re-transcribe instruction…" : "Re-transcribe…"}
            </button>
            {!isEdit && (
              <button type="button" className="btn sm" disabled={!text || busy || !!work} onClick={() => void reclean()}>
                <Icon name="spark" />{work === "clean" ? "Cleaning…" : "Re-run clean-up"}
              </button>
            )}
            <a className="btn sm ghost" href={hrefFor.job(d.job_id)}>Open recording</a>
            {noTextModel && <span className="dk-why">Re-run needs a text model — <a href={hrefFor.systemSection("text-model")}>set one up in Wording</a></span>}
            {noOriginal && <span className="dk-why">Re-run edit needs the original text — it wasn&apos;t kept.</span>}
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
                setReedit(false);
                setConfirmDel((c) => !c);
              }}
            >
              Delete
            </button>
          </div>
          {err && <p className="dk-err" role="alert">{err}</p>}
          {reedit && (
            <form
              className="dk-retx dk-reedit"
              role="group"
              aria-label="Re-run edit"
              aria-busy={work === "edit" || undefined}
              onSubmit={(e) => {
                e.preventDefault();
                void rerunEdit();
              }}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  closeReedit();
                }
              }}
            >
              <label>
                Instruction
                <input
                  ref={instrBox}
                  type="text"
                  value={instr}
                  maxLength={500}
                  dir={isRtl(instr) ? "rtl" : undefined}
                  disabled={work === "edit"}
                  onChange={(e) => setInstr(e.target.value)}
                />
              </label>
              <span className="dk-note">
                Runs on the original with the text model. Nothing is pasted — the new result replaces this one, ready to copy.
              </span>
              <span className="cb">
                <button type="button" className="btn sm" onClick={closeReedit}>Cancel</button>
                <button type="submit" className="btn sm primary" disabled={!instr.trim() || work === "edit"}>
                  {work === "edit" ? "Editing…" : "Re-run edit"}
                </button>
              </span>
            </form>
          )}
          {retx && (
            <div
              className="dk-retx"
              role="group"
              aria-label={isEdit ? "Re-transcribe instruction" : "Re-transcribe"}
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
                {isEdit
                  ? `Runs on ${ctx.workerName} from the kept audio. Re-transcribes the instruction only — the edit is not run again.`
                  : `Runs on ${ctx.workerName} from the kept audio. Nothing is pasted — the new text replaces this one, ready to copy.`}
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

function TextRowView({ row, copied, onCopy }: { row: TextRow; copied: boolean; onCopy: () => void }) {
  const { label, text, pasted, note, tag, op, noCopy, copyLabel } = row;
  return (
    <>
      <dt>{label}</dt>
      <dd>
        <span className={`dk-t${text ? "" : " none"}`} dir={isRtl(text) ? "rtl" : undefined}>
          {text ?? note}
          {text && pasted && <span className="dk-tag">pasted</span>}
          {text && tag && <span className={`dk-tag${tag === "copied" ? " muted" : ""}`}>{tag}</span>}
          {text && op && <span className="dk-op">{op}</span>}
        </span>
        {text && !noCopy && (
          <button type="button" className={`btn sm ghost${copied ? " dk-ok" : ""}`} aria-label={copied ? `${label}: copied` : copyLabel ?? `Copy ${label}`} onClick={onCopy}>
            <Icon name={copied ? "check" : "copy"} />
            {copied ? "Copied" : "Copy"}
          </button>
        )}
      </dd>
    </>
  );
}
