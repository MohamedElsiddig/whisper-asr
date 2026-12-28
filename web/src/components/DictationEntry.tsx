import { Fragment, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { AskAgainResult, AssistantReply, Dictation, DictationStyle, ModelKey } from "../api/types";
import { normaliseAskAgain } from "../lib/assistant";
import { copyText } from "../lib/clipboard";
import {
  answerOf,
  appOf,
  assistantCloud,
  assistantErrorText,
  assistantPending,
  linksOf,
  providerOf,
  questionOf,
  withAsking,
  clientName,
  codeWords,
  copyTextOf,
  defaultRetxModel,
  deviceOf,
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
import { CloudIcon } from "./Cloud";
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
  /** #75: the Text model's name for the Ask again note (`sample-7b-instruct`); null = not known. */
  textModel?: string | null;
}

const STEP_ICON: Record<Exclude<StepView["tone"], "off">, IconName> = { ok: "check", warn: "alert", bad: "x", busy: "restart" };

function Steps({ list, long = false }: { list: StepView[]; long?: boolean }) {
  if (!list.length) return null;
  return (
    <ul className={`dk-steps${long ? " long" : ""}`} aria-label="Steps">
      {list.map((s) => (
        <li key={s.key} className={`dk-st ${s.tone}`}>
          {/* #73: Off is the owner's choice — a muted dash, never a warning */}
          {s.tone === "off" ? (
            <span className="dk-dash" aria-hidden="true">–</span>
          ) : s.cloud ? (
            // #75: a cloud Text model answered — the cloud glyph (amber) says so; the word carries it too
            <CloudIcon className="i dk-cl" />
          ) : (
            <Icon name={STEP_ICON[s.tone]} />
          )}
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
  const isAsk = d.mode === "assistant";
  const [work, setWork] = useState<"retx" | "clean" | "edit" | "ask" | "confirm" | "stop" | "delete" | null>(null);
  // #74 §3.4 Re-running: the take reads "Editing" while the console's Re-run edit is out; the old result stays.
  // #75 §3.4: the same for Ask again — "Asking" while the request is out, the old answer stays until the new one.
  const shown = work === "edit" ? withEditing(d) : work === "ask" ? withAsking(d, ctx.textModel) : d;
  const st = statusOf(shown, { mac: ctx.mac });
  const text = copyTextOf(d);
  const busy = isBusy(d) || work === "edit" || work === "ask";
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
  /** #75 Ask again…: the inline row and its (editable) question; a confirm / choose the console must answer. */
  const [askOpen, setAskOpen] = useState(false);
  const [qText, setQText] = useState("");
  const [confirm, setConfirm] = useState<{ token: string; prompt: string; documents: boolean } | null>(null);
  const [picks, setPicks] = useState<{ token: string; label: string }[] | null>(null);
  /** The task Ask again started (Stop cancels it) when the entry doesn't name one itself. */
  const [taskId, setTaskId] = useState<string | null>(null);
  const askBtn = useRef<HTMLButtonElement>(null);
  const askBox = useRef<HTMLInputElement>(null);
  const focusAsk = useRef(false);
  const m = useProviderMenu();
  const delBtn = useRef<HTMLButtonElement>(null);
  const retxBtn = useRef<HTMLButtonElement>(null);
  const modelSel = useRef<HTMLSelectElement>(null);
  const reeditBtn = useRef<HTMLButtonElement>(null);
  const instrBox = useRef<HTMLInputElement>(null);

  useEffect(() => () => clearTimeout(copyTimer.current), []);
  // The model list arrives after the first render (workers / health): keep the pick valid, Cohere first.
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
  useEffect(() => {
    if (askOpen) askBox.current?.focus();
  }, [askOpen]);
  // After a re-run lands the button is enabled again only once `work` clears: focus it then, not before.
  const focusReedit = useRef(false);
  useEffect(() => {
    if (work === null && focusReedit.current) {
      focusReedit.current = false;
      reeditBtn.current?.focus();
    }
    if (work === null && focusAsk.current) {
      focusAsk.current = false;
      askBtn.current?.focus();
    }
  }, [work]);

  // #73: a take cleaned with Per app re-resolves from its app with the current rules (the server keeps `auto` when no
  // style is sent); a resolved Off is never replayed as a style.
  const lastAuto = !!d.steps?.cleanup?.auto || (d.steps?.cleanup?.tone != null && d.steps.cleanup.tone.source !== "explicit");
  const lastStyle = asStyle(d.steps?.cleanup?.style) ?? ctx.cleanupStyle ?? "light";
  // the "Clean up again" tick: the app's current style, else how this take was cleaned (Per app stays Per app)
  // #74: an edit entry has nothing to clean up (the backend answers 409 mode_unsupported) — no tick, no Re-run clean-up.
  const cleanStyle: DictationStyle | null = isEdit || isAsk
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
    setAskOpen(false);
    setErr(null);
    setRetx(true);
  }

  // ---- #75 Ask again… (inline, editable, never pastes; a documents question asks first, here)
  const question = questionOf(d);
  function openAsk() {
    onToggle(true);
    setConfirmDel(false);
    setRetx(false);
    setErr(null);
    setQText(question ?? "");
    setAskOpen(true);
  }
  const closeAsk = () => {
    setAskOpen(false);
    askBtn.current?.focus();
  };

  /** Show what an Ask again / confirm answered: the entry (or a fresh read of it), and a confirm or choice to make. */
  async function settle(r: AskAgainResult) {
    const reply: AssistantReply | null = r.reply;
    if (reply?.status === "running" && reply.id) setTaskId(reply.id);
    else setTaskId(null);
    if (reply?.status === "confirm" && reply.confirm?.token) {
      setConfirm({ token: reply.confirm.token, prompt: reply.confirm.prompt || "Go ahead?", documents: reply.intent === "documents" });
    } else if (reply?.status === "choose" && reply.choices?.length) {
      setPicks(reply.choices.slice(0, 3));
    }
    if (r.dictation) onUpdate(r.dictation);
    else {
      try {
        onUpdate(await api.dictation(d.id));
      } catch {
        /* the `dictations` topic brings it */
      }
    }
  }

  async function askAgain() {
    const v = qText.trim().replace(/\s+/g, " ");
    if (!v || work) return;
    setWork("ask");
    setErr(null);
    setConfirm(null);
    setPicks(null);
    try {
      const raw = await api.askAgain(d.id, v !== (question ?? "").trim() ? { text: v } : {});
      setAskOpen(false);
      await settle(normaliseAskAgain(raw));
      focusAsk.current = true;
    } catch (e) {
      setErr(assistantErrorText(errorCode(e), `Couldn't ask again: ${e instanceof Error ? e.message : String(e)}`));
    } finally {
      setWork(null);
    }
  }

  async function answerConfirm(token: string, accept: boolean) {
    if (work) return;
    setWork("confirm");
    setErr(null);
    try {
      const reply = await api.askConfirm(d.id, token, accept);
      setConfirm(null);
      setPicks(null);
      await settle({ dictation: null, reply });
    } catch (e) {
      const code = errorCode(e);
      setErr(assistantErrorText(code, `Couldn't answer: ${e instanceof Error ? e.message : String(e)}`));
      if (code === "expired" || code === "used" || code === "unknown_token") {
        setConfirm(null);
        setPicks(null);
      }
    } finally {
      setWork(null);
    }
  }

  /** Cancel on "Which recording?": decline the token too (like the confirm card), so the entry stops waiting. */
  async function declinePicks() {
    const token = picks?.[0]?.token;
    setPicks(null);
    if (!token || work) return;
    setWork("confirm");
    setErr(null);
    try {
      await settle({ dictation: null, reply: await api.askConfirm(d.id, token, false) });
    } catch (e) {
      const code = errorCode(e);
      // already gone (unknown / used / expired): nothing left to decline
      if (code !== "unknown_token" && code !== "used" && code !== "expired" && code !== "not_found") {
        setErr(assistantErrorText(code, `Couldn't cancel: ${e instanceof Error ? e.message : String(e)}`));
      }
    } finally {
      setWork(null);
    }
  }

  const runningTask = isAsk && d.steps?.assistant?.status === "running" ? d.steps.assistant.task_id ?? taskId : null;
  async function stop() {
    if (!runningTask || work) return;
    setWork("stop");
    setErr(null);
    try {
      const reply = await api.assistantCancel(runningTask);
      await settle({ dictation: null, reply });
    } catch (e) {
      setErr(assistantErrorText(errorCode(e), `Couldn't stop it: ${e instanceof Error ? e.message : String(e)}`));
    } finally {
      setWork(null);
    }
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
      // D2/D3: the default pick is left to the server (implicit), so an out-of-14 take on Cohere runs Turbo with a note
      const next = await api.retranscribeDictation(d.id, { ...(model !== defaultRetxModel(choices) ? { model } : {}), cleanup: !!cleanStyle && cleanAgain, ...(cleanStyle && cleanAgain ? { style: cleanStyle } : {}) });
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

  // #75: a question is often asked with no app in front — the meta line then starts at the client
  const app = isAsk && !d.app?.name?.trim() ? "" : appOf(d);
  // #77-4 A: a take sent with a key names its device (`Studio Mac`) where the client word (`Mac`) was; tooltip = the key's name
  const dev = deviceOf(d.device);
  const clientWord: React.ReactNode = dev ? (
    <span className="dk-dev" title={dev.full}><Icon name="device" />{dev.short}</span>
  ) : clientName(d.client);
  const meta = [app, clientWord, modeOf(shown), secOf(d.audio_sec)].filter(Boolean);
  const noOriginal = isEdit && !d.text?.original;
  const noTextModel = (isEdit && d.steps?.edit?.code === "no_text_model") || (isAsk && d.steps?.assistant?.code === "no_text_model");
  const answer = answerOf(d);
  const cloud = isAsk && !!answer && assistantCloud(d.steps?.assistant);
  const links = isAsk ? linksOf(d) : [];
  const target = links[0] ?? null;
  const asking = isAsk && assistantPending(shown.steps?.assistant);
  const rowCopyLabel = isEdit
    ? d.text?.edited && d.steps?.edit?.status === "ok" ? "Copy the result" : "Copy the original"
    : isAsk ? (answer ? "Copy the answer" : "Copy the question") : null;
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
          {/* #75-1 A: an answer is marked by its question (with no answer the question is the headline) */}
          {isAsk && answer && question && (
            <span className="ins ask" dir={isRtl(question) ? "rtl" : undefined}><Icon name="ask" />“{question}”</span>
          )}
          {meta.map((x, i) => (
            <Fragment key={i}>
              <span>{x}</span>
              {i === 0 && toneMeta && <span className="dk-mt">{toneMeta}</span>}
            </Fragment>
          ))}
          {noAudio && <span className="gone">audio deleted</span>}
          {cloud && (
            <span className="dk-cloud" title={`Answered by ${providerOf(d.steps?.assistant)} (cloud)`}>
              <CloudIcon className="i" />cloud
            </span>
          )}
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
              {isAsk && (
                <button type="button" role="menuitem" disabled={busy || !question} onClick={() => { m.setOpen(false); openAsk(); }}>
                  <Icon name="ask" />Ask again…
                </button>
              )}
              <button type="button" role="menuitem" disabled={noAudio || busy} onClick={() => { m.setOpen(false); openRetx(); }}>
                <Icon name="restart" />{isEdit ? "Re-transcribe instruction…" : isAsk ? "Re-transcribe question…" : "Re-transcribe…"}
              </button>
              {!isEdit && !isAsk && (
                <button type="button" role="menuitem" disabled={!text || busy || !!work} onClick={() => { m.setOpen(false); void reclean(); }}>
                  <Icon name="spark" />Re-run clean-up
                </button>
              )}
              {isAsk ? (
                target && (
                  <a role="menuitem" href={target.href} dir="auto" onClick={() => m.setOpen(false)}>
                    <Icon name="note" />Open “{cut(target.label, 22)}”
                  </a>
                )
              ) : (
                <a role="menuitem" href={hrefFor.job(d.job_id)} onClick={() => m.setOpen(false)}>
                  <Icon name="note" />Open recording
                </a>
              )}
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
                  setAskOpen(false);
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
            {textRowsOf(shown).map((r) =>
              r.key === "answer" && asking && !r.text ? (
                <Fragment key={r.key}>
                  <dt>{r.label}</dt>
                  <dd>
                    <AskProgress d={shown} />
                  </dd>
                </Fragment>
              ) : (
                <TextRowView key={r.key} row={r} copied={copied === r.key} onCopy={() => void copy(r.key, r.copyValue ?? r.text)} />
              ),
            )}
            {links.length > 0 && (
              <>
                <dt>Sources</dt>
                <dd>
                  <span className="dk-src">
                    {links.map((l, i) => (
                      <a key={`${i}-${l.href}`} href={l.href} dir="auto">
                        {links.length > 1 && <span className="n">[{i + 1}]</span>}
                        <Icon name="note" />
                        {l.label}
                      </a>
                    ))}
                  </span>
                </dd>
              </>
            )}
            <dt>Steps</dt>
            <dd className="block"><Steps list={stepsOf(shown, true)} long /></dd>
            <dt>Take</dt>
            <dd><span className="sub">{takeLine(d, ctx.audioNote)}</span></dd>
          </dl>
          <div className="dk-dacts">
            {isAsk && (
              <button
                ref={askBtn}
                type="button"
                className="btn sm"
                disabled={busy || !question}
                aria-expanded={askOpen}
                onClick={() => (askOpen ? closeAsk() : openAsk())}
              >
                <Icon name="ask" />{work === "ask" ? "Asking…" : "Ask again…"}
              </button>
            )}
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
              <Icon name="restart" />{isEdit ? "Re-transcribe instruction…" : isAsk ? "Re-transcribe question…" : "Re-transcribe…"}
            </button>
            {!isEdit && !isAsk && (
              <button type="button" className="btn sm" disabled={!text || busy || !!work} onClick={() => void reclean()}>
                <Icon name="spark" />{work === "clean" ? "Cleaning…" : "Re-run clean-up"}
              </button>
            )}
            {isAsk ? (
              target && (
                <a className="btn sm ghost" href={target.href} dir="auto">Open “{cut(target.label, 22)}”</a>
              )
            ) : (
              <a className="btn sm ghost" href={hrefFor.job(d.job_id)}>Open recording</a>
            )}
            {runningTask && (
              <button type="button" className="btn sm ghost" disabled={work === "stop"} onClick={() => void stop()}>
                <Icon name="stop" />{work === "stop" ? "Stopping…" : "Stop"}
              </button>
            )}
            {noTextModel && (
              <span className="dk-why">
                {isAsk ? "Ask again needs a text model" : "Re-run needs a text model"} — <a href={hrefFor.systemSection("text-model")}>set one up in Text model</a>
              </span>
            )}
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
                setAskOpen(false);
                setConfirmDel((c) => !c);
              }}
            >
              Delete
            </button>
          </div>
          {err && <p className="dk-err" role="alert">{err}</p>}
          {askOpen && (
            <form
              className="dk-retx dk-reedit dk-ask"
              role="group"
              aria-label="Ask again"
              aria-busy={work === "ask" || undefined}
              onSubmit={(e) => {
                e.preventDefault();
                void askAgain();
              }}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  closeAsk();
                }
              }}
            >
              <label>
                Question
                <input
                  ref={askBox}
                  type="text"
                  value={qText}
                  maxLength={500}
                  dir={isRtl(qText) ? "rtl" : undefined}
                  disabled={work === "ask"}
                  onChange={(e) => setQText(e.target.value)}
                />
              </label>
              <span className="dk-note">
                Runs here with the Text model{ctx.textModel ? ` (${ctx.textModel})` : ""}. Nothing is pasted; the new answer replaces this one. Documents still ask first.
              </span>
              <span className="cb">
                <button type="button" className="btn sm" onClick={closeAsk}>Cancel</button>
                <button type="submit" className="btn sm primary" disabled={!qText.trim() || work === "ask"}>
                  {work === "ask" ? "Asking…" : "Ask again"}
                </button>
              </span>
            </form>
          )}
          {confirm && (
            <div
              className="dk-conf"
              role="alertdialog"
              aria-labelledby={`${detId}-cf`}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  void answerConfirm(confirm.token, false);
                }
              }}
            >
              <p id={`${detId}-cf`}>
                <b>{confirm.prompt}</b>
                {confirm.documents && <> It may be a paid cloud call — the transcript is sent to the provider it names.</>}
              </p>
              <span className="cb">
                <button type="button" className="btn sm" autoFocus disabled={work === "confirm"} onClick={() => void answerConfirm(confirm.token, false)}>Cancel</button>
                <button type="button" className="btn sm primary" disabled={work === "confirm"} onClick={() => void answerConfirm(confirm.token, true)}>
                  {confirm.documents ? "Generate" : "Go ahead"}
                </button>
              </span>
            </div>
          )}
          {picks && (
            <div className="dk-conf" role="group" aria-labelledby={`${detId}-ch`}>
              <p id={`${detId}-ch`}><b>Which recording?</b> Pick one — the question runs on it.</p>
              <span className="cb">
                {picks.map((c) => (
                  <button key={c.token} type="button" className="btn sm" dir="auto" disabled={work === "confirm"} onClick={() => void answerConfirm(c.token, true)}>
                    {c.label}
                  </button>
                ))}
                <button type="button" className="btn sm ghost" disabled={work === "confirm"} onClick={() => void declinePicks()}>Cancel</button>
              </span>
            </div>
          )}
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
              aria-label={isEdit ? "Re-transcribe instruction" : isAsk ? "Re-transcribe question" : "Re-transcribe"}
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
                  : isAsk
                    ? `Runs on ${ctx.workerName} from the kept audio. Re-transcribes the question only — use Ask again to get a new answer.`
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
  const { label, text, pasted, note, tag, op, noCopy, copyLabel, intent, cloud, pre } = row;
  const body = (
    <span className={`dk-t${text ? "" : " none"}${pre && text ? " pre" : ""}`} dir={isRtl(text) ? "rtl" : undefined}>
      {text ?? note}
      {text && pasted && <span className="dk-tag">pasted</span>}
      {text && tag && <span className={`dk-tag${tag === "copied" ? " muted" : ""}`}>{tag}</span>}
      {text && op && <span className="dk-op">{op}</span>}
      {text && intent && <span className="dk-intent">{intent}</span>}
    </span>
  );
  return (
    <>
      <dt>{label}</dt>
      <dd>
        {cloud ? (
          <div className="dk-acol">
            {body}
            {/* #75 (owner A2): a cloud Text model answered — say what left the machine, under the answer */}
            <div className="dk-cnote" role="note">
              <CloudIcon className="i" />
              <span>
                <b>Answered by {cloud} (cloud).</b> The matching transcript lines left this machine; audio stayed here. Set in{" "}
                <a href={hrefFor.systemSection("text-model")}>Text model</a>.
              </span>
            </div>
          </div>
        ) : (
          body
        )}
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

/** `Weekly sync and the long…` — a target's name on a button. */
const cut = (t: string, n: number) => (t.length > n ? `${t.slice(0, n - 1).trimEnd()}…` : t);

/** #75 §3.4 Asking: a progress bar (indeterminate without a count) and `Summarising part 2 of 4 · <model>`. */
function AskProgress({ d }: { d: Dictation }) {
  const a = d.steps?.assistant;
  const p = a?.progress;
  const pct = p?.total ? Math.max(0, Math.min(100, Math.round(((p.done ?? 0) / p.total) * 100))) : null;
  const step = p?.step?.trim();
  const words = a?.status === "running"
    ? [step ? step.charAt(0).toUpperCase() + step.slice(1) : "Asking", a.model ?? ""].filter(Boolean).join(" · ")
    : a?.status === "choose" ? "Waiting for you to pick a recording" : "Waiting for your yes or no";
  return (
    <span className="dk-prog" role="status">
      <span
        className={`bar${pct == null ? " ind" : ""}`}
        role="progressbar"
        aria-label="Answer progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct ?? undefined}
      >
        <i style={pct == null ? undefined : { width: `${pct}%` }} />
      </span>
      {words}
    </span>
  );
}
