import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiError } from "../api/client";
import type { CustomAddInput } from "../api/types";
import type { CustomModels } from "../lib/vram";
import {
  EMPTY_DRAFT,
  UNREADABLE,
  addBlocker,
  afterLine,
  archDeadEnd,
  archDeadEndNote,
  canAdd,
  cardLine,
  chosenFile,
  FALLBACK_LABEL,
  FALLBACK_REPO,
  fileBlockReason,
  fileMeta,
  fileSize,
  filesLine,
  firstAllowed,
  licenceLabel,
  normaliseInspect,
  parseRepoInput,
  stepChip,
  stepShort,
  stepValid,
  budgetLine,
  type AddCard,
  type AddDraft,
  type AddGate,
  type AddStep,
  type CustomInspect,
} from "../lib/addModel";
import { customInspect } from "../lib/builtin";
import { Icon } from "./Icons";

/** A refusal as the step shows it: the worker's sentence, and the `code` that decides whether to offer Retry. */
interface Refusal {
  text: string;
  code: string | null;
}

export interface AddModelDialogProps {
  /** The card's custom block — the worker's caps and what the custom models use now. */
  custom: CustomModels | null;
  /** The card's own memory, for step 4's `This card` and fit sentence (never recomputed here). */
  card: AddCard;
  /**
   * Add the chosen file and start its download. Resolves the refusal's sentence, or the row the worker's
   * answer listed (49/Q3: the panel never selects it).
   */
  onAdd: (body: CustomAddInput) => Promise<{ error: string | null; row: { key: string; label: string } | null }>;
  onAdded: (row: { key: string; label: string }) => void;
  onClose: () => void;
  /** The quiet `Add model…` link: focus goes back there on close, Esc or Cancel (design §9). */
  trigger: React.RefObject<HTMLElement | null>;
}

/** The refusal's sentence and code from an `ApiError` — the app forwards the worker's `{error, code}` body. */
function refusalOf(e: unknown): Refusal {
  if (e instanceof ApiError) {
    const code = (e.body as { code?: unknown } | null)?.code;
    return { text: e.message, code: typeof code === "string" ? code : null };
  }
  return { text: e instanceof Error ? e.message : String(e), code: null };
}

/**
 * Change 49 B2 (approved 2026-10-26): **Add a model** — a custom GGUF from Hugging Face, in four steps, one
 * question each (spec `p49-custom-models.md` §3).
 *
 * The shell is the app's own modal (`.li-back` / `.li-dlg` / `.lh` / `.lb` / `.lf`, change 36) so this is one
 * dialog, not a second one; everything it adds is `.cm-*`. The steps:
 *
 * 1. **Source** — Hugging Face, with `ModelScope` visible, disabled and explained.
 * 2. **Repository** — `owner/name` (or a `huggingface.co` address); `Continue` asks the worker to resolve it,
 *    read the licence and the GGUF headers and list the files. Nothing is downloaded.
 * 3. **File** — one row per single-file GGUF, with the worker's own refusal on a blocked row.
 * 4. **Licence and this card** — the licence, the fit, the budget, the pinned commit, and the required tick.
 *
 * Every refusal is the worker's sentence, printed beside the control that caused it; the primary is off when
 * the reason cannot be fixed from here, and the way out is named. `Add model` never selects the new model.
 */
export function AddModelDialog({ custom, card, onAdd, onAdded, onClose, trigger }: AddModelDialogProps) {
  const [step, setStep] = useState<AddStep>(1);
  const [draft, setDraft] = useState<AddDraft>(EMPTY_DRAFT);
  const [inspect, setInspect] = useState<CustomInspect | null>(null);
  const [checking, setChecking] = useState(false);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<Refusal | null>(null);
  /**
   * The synchronous guard for the primary. `adding` is state and only lands on the next render, so two updates
   * dispatched before that render (a double click, a keyboard repeat) would both pass a state check and post the
   * model twice. This ref closes that window; the button's `disabled` is the visible half of the same rule.
   */
  const submitting = useRef(false);
  const dlg = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  /** A lookup that answers after the dialog was closed must not touch a gone tree (Esc during `Checking…`). */
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const close = useCallback(() => {
    onClose();
    // The dialog removes itself; focus goes back to the link that opened it, never lost to <body>.
    requestAnimationFrame(() => trigger.current?.focus());
  }, [onClose, trigger]);

  const gate: AddGate = { inspect, card };
  const file = chosenFile(draft, inspect);
  const blocker = addBlocker(draft, gate);
  const canSubmit = canAdd(draft, gate);
  const tickOff = blocker !== null;

  /**
   * Focus lands on the step's first control when it opens (design §9): the checked radio in step 1, the
   * repository field in step 2, the first file in step 3 and the tick in step 4. Nothing else steals it, so a
   * wrong field keeps the caret while it is corrected.
   */
  useEffect(() => {
    const el =
      body.current?.querySelector<HTMLElement>("[data-autofocus]:not(:disabled)") ??
      body.current?.querySelector<HTMLElement>("input:not(:disabled), button:not(:disabled), a[href]");
    el?.focus();
  }, [step]);

  // Esc closes; Tab stays inside the dialog (the modal is the only thing on screen). Same rule as change 36.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close();
        return;
      }
      if (e.key !== "Tab") return;
      const items = [...(dlg.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input, a[href]') ?? [])];
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [close]);

  /** Step 2's `Continue`: the worker resolves the repository; the field stays editable on a refusal. */
  async function check() {
    const parsed = parseRepoInput(draft.repoInput);
    if (!parsed.ok) {
      setError({ text: parsed.error, code: parsed.code });
      field.current?.focus();
      return;
    }
    setChecking(true);
    setError(null);
    try {
      const raw = await customInspect({
        source: "hf",
        repo: parsed.repo,
        ...(parsed.revision ? { revision: parsed.revision } : {}),
      });
      if (!alive.current) return;
      const ins = normaliseInspect(raw);
      if (!ins) {
        setError({ text: UNREADABLE, code: null });
        return;
      }
      setInspect(ins);
      // The pin is the **resolved commit** (49f): the download and the stored entry use it, never `main`.
      setDraft((d) => ({
        ...d,
        repo: ins.repo,
        revision: ins.revision,
        file: firstAllowed(ins.files)?.name ?? null,
        licenceAck: false,
      }));
      setStep(3);
    } catch (e) {
      if (alive.current) setError(refusalOf(e));
    } finally {
      if (alive.current) setChecking(false);
    }
  }

  /** Step 4's `Add model`: the tick is required, and nothing is selected afterwards (49/Q3). */
  async function submit() {
    if (submitting.current || !canSubmit || !draft.repo || !draft.file) return;
    submitting.current = true;
    setAdding(true);
    setError(null);
    try {
      const answer = await onAdd({
        source: "hf",
        repo: draft.repo,
        file: draft.file,
        ...(draft.revision ? { revision: draft.revision } : {}),
        licence_ack: true,
      });
      if (!alive.current) return;
      if (answer.error) {
        setError({ text: answer.error, code: null });
        return;
      }
      if (answer.row) onAdded(answer.row);
      // The card names the download itself; a 200 (already listed / busy) is not an error, and its own
      // `builtin.custom.warning` says why no progress line appeared.
      close();
    } finally {
      submitting.current = false;
      if (alive.current) setAdding(false);
    }
  }

  function back() {
    setError(null);
    setStep((s) => (s > 1 ? ((s - 1) as AddStep) : s));
  }

  /**
   * Step 3's dead end (owner, 2026-10-29): a repository where this worker's llama.cpp has no such architecture,
   * so every row is refused and the dialog has no way forward. The note above the list names it and offers one
   * small repository the build does read — back to step 2 with the field filled, and **nothing** looked up here
   * (Continue asks the worker, as it always does).
   */
  function tryFallback() {
    setError(null);
    setInspect(null);
    setDraft({ ...EMPTY_DRAFT, repoInput: FALLBACK_REPO });
    setStep(2);
  }

  const primary = () => {
    if (step === 1) setStep(2);
    else if (step === 2) void check();
    else if (step === 3) setStep(4);
    else void submit();
  };

  const primaryLabel = adding
    ? "Starting…"
    : step === 2 && checking
      ? "Checking…"
      : step === 4
        ? "Add model"
        : "Continue";
  /**
   * Steps 1/3/4 follow the state machine. Step 2's `Continue` stays pressable while the field holds something
   * that is not an id: §6-2 wants the id sentence **under the field**, and a disabled button could never say
   * it (Enter asks the same question). Only an in-flight lookup turns it off.
   */
  const primaryOff =
    step === 4 ? !canSubmit || adding : step === 2 ? checking : !stepValid(step, draft, gate);
  /** Only a field the owner can fix marks the field itself; a 404 or an unreachable Hub leaves it alone. */
  const fieldBad = step === 2 && error !== null && ["bad_repo", "file_url", "host"].includes(error.code ?? "");
  const licence = licenceLabel(inspect?.licence ?? null);
  const after = afterLine(inspect?.disk ?? custom, file?.sizeMb ?? 0);
  /** Step 3's architecture dead end (§ above `tryFallback`): `null` whenever any file can be added. */
  const deadEnd = archDeadEnd(inspect);

  return createPortal(
    <>
      <div
        className="li-back"
        aria-hidden="true"
        onMouseDown={(e) => {
          // Keep the browser's default mousedown from moving focus to <body> after the dialog closes (QA D1,
          // the same rule the worker wizard follows).
          e.preventDefault();
          close();
        }}
      />
      <div className="li-dlg cm-dlg" role="dialog" aria-modal="true" aria-labelledby="cm-h" ref={dlg}>
        <div className="lh">
          {step > 1 && (
            /* The footer already carries `Back`; this chevron says what it does, so the dialog never exposes
               two controls with the same accessible name (QA D2) and both stay reachable. */
            <button type="button" className="iconbtn cm-backbtn" aria-label="Back to the previous step" onClick={back}>
              <Icon name="chev" />
            </button>
          )}
          <h3 id="cm-h">Add a model</h3>
          {/* The step is announced as it changes (design §9): a sighted owner sees the chip, a screen reader
              hears the new question's step without hunting for it. The title is the dialog's **name**
              (`aria-labelledby`), so on a phone it never gives way — the chip is the secondary half and
              shows `Step N of 4` there while its accessible name stays the full one. */}
          <span className="cm-step" aria-live="polite" aria-label={stepChip(step)}>
            <span className="cm-step-full">{stepChip(step)}</span>
            <span className="cm-step-short">{stepShort(step)}</span>
          </span>
          <button type="button" className="iconbtn" aria-label="Close" onClick={close}>
            <Icon name="x" />
          </button>
        </div>

        <div className="lb" ref={body} aria-busy={checking || adding}>
          {step === 1 && (
            <>
              <h4>Where does the model come from?</h4>
              <p className="cm-sub">The worker downloads one GGUF file and keeps it beside the built-in models.</p>
              <label className="cm-src on">
                <input type="radio" name="cm-src" value="hf" checked readOnly data-autofocus />
                <span className="cm-src-t">
                  <b>Hugging Face</b>
                  <small>Any public GGUF repo — unsloth, Qwen, lmstudio-community.</small>
                </span>
              </label>
              <label className="cm-src off" aria-disabled="true">
                <input type="radio" name="cm-src" value="modelscope" disabled />
                <span className="cm-src-t">
                  <b>ModelScope</b>
                  <small>A second registry, with its own CDN and licence metadata.</small>
                </span>
                <span className="cm-soon">Coming soon</span>
              </label>
              <p className="li-help">
                Only public repositories. The worker has no account and no token, so a private or gated repo
                cannot be fetched.
              </p>
            </>
          )}

          {step === 2 && (
            <>
              <h4>Which repository?</h4>
              <p className="cm-sub">
                Paste the id from the model page URL — the part after <code>huggingface.co/</code>.
              </p>
              <div className="li-fld" data-bad={fieldBad ? "1" : undefined}>
                <Icon name="folder" />
                <input
                  ref={field}
                  type="text"
                  spellCheck={false}
                  value={draft.repoInput}
                  readOnly={checking}
                  placeholder="owner/name — e.g. unsloth/Qwen3.5-4B-GGUF"
                  aria-label="Repository"
                  aria-invalid={fieldBad || undefined}
                  aria-describedby={fieldBad ? "cm-err" : undefined}
                  onChange={(e) => {
                    setDraft((d) => ({ ...d, repoInput: e.target.value }));
                    setError(null);
                  }}
                  onKeyDown={(e) => {
                    if (e.key !== "Enter") return;
                    e.preventDefault();
                    if (!checking) void check();
                  }}
                />
              </div>
              {error && (
                <div className="li-err cm-err" id="cm-err" role="alert">
                  <Icon name="alert" />
                  <div>
                    {error.text}
                    {error.code === "unreachable" && (
                      <span className="cm-retry">
                        <button type="button" className="btn sm" disabled={checking} onClick={() => void check()}>
                          Retry
                        </button>
                      </span>
                    )}
                  </div>
                </div>
              )}
              <p className="li-help">
                Public GGUF repositories only. The repository&apos;s licence and files are read before anything is
                downloaded.
              </p>
              {checking && (
                <p className="cm-checkline" role="status">
                  <span className="spin" aria-hidden="true" />
                  Reading the repository…
                </p>
              )}
            </>
          )}

          {step === 3 && inspect && (
            <>
              <h4>Which file?</h4>
              <p className="cm-repo">
                <code>{inspect.repo}</code>
                <span>{filesLine(inspect.files.length)}</span>
              </p>
              {/* The dead end says so once, above the rows — seven identical refusals with no way forward is not
                  a choice. The rows stay: each one is where the worker's own sentence belongs. */}
              {deadEnd && (
                <div className="cm-note">
                  <Icon name="alert" />
                  <p>{archDeadEndNote(deadEnd.arch)}</p>
                  <button type="button" className="btn sm cm-note-act" onClick={tryFallback}>
                    {FALLBACK_LABEL}
                  </button>
                </div>
              )}
              <div className="cm-files" role="radiogroup" aria-label="GGUF file">
                {inspect.files.map((row) => {
                  const blocked = fileBlockReason(row);
                  return (
                    <label
                      key={row.name}
                      className={`cm-file${row.name === draft.file ? " on" : ""}${blocked ? " off" : ""}`}
                      aria-disabled={blocked ? "true" : undefined}
                    >
                      <input
                        type="radio"
                        name="cm-file"
                        value={row.name}
                        checked={row.name === draft.file}
                        disabled={!!blocked}
                        onChange={() => setDraft((d) => ({ ...d, file: row.name, licenceAck: false }))}
                      />
                      <span className="cm-file-t">
                        <span className="nm">
                          <b>{row.name}</b>
                          <span className="qs">
                            {row.quant && <span className="cm-quant">{row.quant}</span>}
                            <span className="sz">{fileSize(row)}</span>
                          </span>
                        </span>
                        <small className={blocked ? "why" : undefined}>{blocked ?? fileMeta(row)}</small>
                      </span>
                    </label>
                  );
                })}
              </div>
              {inspect.warnings.map((w) => (
                <p key={w} className="li-help">
                  {w}
                </p>
              ))}
              <p className="li-help">
                The quant is the quality/size trade-off. Q4_K_M is the usual choice; a bigger quant costs VRAM,
                not speed.
              </p>
            </>
          )}

          {step === 4 && inspect && file && (
            <>
              <h4>Licence and this card</h4>
              <p className="cm-sub">
                {licence ?? "No licence named"} · <code>{inspect.repo}</code> · {file.name}
              </p>
              <dl className="kv cm-sum">
                <dt>Licence</dt>
                <dd>
                  {licence ? (
                    <>
                      Licensed {licence}
                      {inspect.licence.url && (
                        <>
                          {" · "}
                          <a className="link" href={inspect.licence.url} target="_blank" rel="noreferrer">
                            View licence ↗
                          </a>
                        </>
                      )}
                    </>
                  ) : (
                    "—"
                  )}
                </dd>
                <dt>This card</dt>
                <dd>{cardLine(gate, file)}</dd>
                <dt>Disk</dt>
                <dd>{fileSize(file)} on disk · needs a first load to size</dd>
                <dt>Custom models</dt>
                <dd>{after ?? budgetLine(custom) ?? "—"}</dd>
              </dl>
              <p className="li-help cm-pin">
                Pinned to commit {inspect.revisionShort} — a later repo update won&apos;t change this model.
              </p>
              <label className={`cm-tick${tickOff ? " off" : ""}`}>
                <input
                  type="checkbox"
                  checked={draft.licenceAck}
                  disabled={tickOff}
                  data-autofocus
                  onChange={(e) => {
                    setDraft((d) => ({ ...d, licenceAck: e.target.checked }));
                    setError(null);
                  }}
                />
                <span>I&apos;ll use this model under its licence.</span>
              </label>
              {(blocker || error) && (
                <div className="li-err cm-err" role="alert">
                  <Icon name="alert" />
                  <div>{error?.text ?? blocker}</div>
                </div>
              )}
              <p className="li-help">
                The file is checked against Hugging Face&apos;s size and SHA-256 before it is used. It is kept on
                this machine and nothing is sent anywhere.
              </p>
            </>
          )}
        </div>

        <div className="lf">
          <button type="button" className="btn ghost" onClick={step > 1 ? back : close}>
            {step > 1 ? "Back" : "Cancel"}
          </button>
          <span className="sp" />
          <button type="button" className="btn primary" disabled={primaryOff} onClick={primary}>
            {primaryLabel}
          </button>
        </div>
      </div>
    </>,
    document.body,
  );
}
