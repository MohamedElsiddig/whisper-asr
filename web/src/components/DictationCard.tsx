/**
 * P8 · S4 (change 42i, approved): the Dictation setup card — one click installs the native Linux
 * dictation app on this machine.
 *
 * The web UI runs inside the app container, so it can never write the host's `~/.local`, the KDE menu
 * or `~/.config/autostart`: every action here is a request to the host helper through /api/dictate.
 * Linux only — on macOS the Swift menu-bar app owns dictation, so the card renders nothing.
 *
 * Card layout follows the approved design: one primary in the header's `.end` (owner's rule: actions
 * top-right, never on the card's bottom edge), app rows in the shared `.kv` shape, and a `.hint`
 * footer as the last element.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { useStore } from "../api/store";
import {
  chordFromKey,
  DEFAULT_CHORDS,
  isModifierKey,
  isShortcutConflict,
  languageName,
} from "../lib/dictate";
import type { DictateActionInput, DictateInfo, DictateStep } from "../api/types";

/** While an installer action runs, the card re-reads the state every 1.5 s (design 42i §8). */
export const DICTATE_POLL_MS = 1500;

/** A queued action the helper never reports back is given up on after this long (~60 s). */
export const DICTATE_PENDING_TIMEOUT_MS = 60000;

/** The command the shortcut can also be bound to by hand. */
const COMMAND = "whisper-dictate --toggle";

/** Actions that own the whole card while they run (Installing… / Removing…), and the Error state after. */
const MAJOR = new Set(["enable", "turn_off", "uninstall"]);

type ShortcutKey = "dictate" | "translate";
type Edit = { key: ShortcutKey; step: "recording" | "apply" | "conflict"; chord: string };
type Pending = { id: string; kind: DictateActionInput["action"] };

/** The helper stores "dictate_enable"; the card compares the plain verb. */
const kindOf = (a: string | null | undefined) => (a ?? "").replace(/^dictate_/, "");

function actionError(e: unknown): string {
  if (e instanceof ApiError && e.status === 409) return "Another action is already running on this machine.";
  if (e instanceof ApiError && e.status === 503) return "The host helper is offline. Run make up to enable it.";
  return e instanceof Error ? e.message : String(e);
}

const stepTone = (s: DictateStep["status"]) =>
  s === "done" ? "ok" : s === "running" ? "now" : s === "failed" ? "bad" : "off";

/**
 * The word beside a step: what happened, in the card's own terms (never colour alone). Removing says
 * "removing…"/"removed" — the same step keys mean the opposite operation.
 */
function stepValue(
  s: DictateStep,
  chords: string,
  ctx: { uninstall: boolean; removeSettings: boolean },
): string {
  if (s.status === "failed") return "failed";
  if (s.status !== "done" && s.status !== "running") return "";
  const now = s.status === "running";
  if (ctx.uninstall) {
    if (s.key === "stop") return now ? "stopping…" : "stopped";
    if (s.key === "settings") return now ? "removing…" : ctx.removeSettings ? "removed" : "kept";
    return now ? "removing…" : "removed";
  }
  if (s.key === "start") return now ? "starting…" : "running";
  if (s.key === "stop") return now ? "stopping…" : "stopped";
  if (s.key === "shortcuts") return now ? "registering…" : chords;
  if (s.key === "open") return now ? "opening…" : "opened";
  if (s.key === "app") return now ? "copying…" : "installed";
  if (s.key === "menu_entry" || s.key === "autostart") return now ? "writing…" : "installed";
  return "";
}

const stepWord = (s: DictateStep["status"]) =>
  s === "done" ? "done" : s === "running" ? "in progress" : s === "failed" ? "failed" : "waiting";

/** Paths in a host error read as code, the way the design draws them; everything else stays text. */
function withPaths(text: string) {
  return text.split(/(~\/[^\s—]+)/g).map((part, i) =>
    part.startsWith("~/") ? <code key={i}>{part}</code> : <span key={i}>{part}</span>,
  );
}

const Tick = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i13">
    <path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const Warn = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i13">
    <path d="M12 4.8 20.5 20h-17L12 4.8Z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
    <path d="M12 10.2v3.9" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
    <circle cx="12" cy="16.9" r="1.1" fill="currentColor" />
  </svg>
);
const Circle = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i12">
    <circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" strokeWidth="2" />
  </svg>
);
const Mic = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 3.4a2.8 2.8 0 0 0-2.8 2.8v5.2a2.8 2.8 0 0 0 5.6 0V6.2A2.8 2.8 0 0 0 12 3.4Z" fill="none" stroke="currentColor" strokeWidth="1.9" />
    <path d="M5.8 11.2a6.2 6.2 0 0 0 12.4 0M12 17.6v2.8M8.8 20.4h6.4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" />
  </svg>
);

export function DictationCard() {
  const platform = useStore((s) => s.host?.platform);
  const linux = platform === "linux";

  const [info, setInfo] = useState<DictateInfo | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [autoDraft, setAutoDraft] = useState<boolean | null>(null);
  const [err, setErr] = useState("");
  const [reveal, setReveal] = useState(false);
  const [rmOpen, setRmOpen] = useState(false);
  const [rmSettings, setRmSettings] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const trigger = useRef<HTMLButtonElement>(null); // the primary (Enable dictation)
  const rmBtn = useRef<HTMLButtonElement>(null);
  const chgBtns = useRef<Record<string, HTMLButtonElement | null>>({});
  const flashTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  /** The helper has reported our action id at least once (a slow install may then run past the window). */
  const seenRef = useRef(false);
  /** Focus the primary once it exists — after a removal the Enable button is only rendered a render later. */
  const wantFocus = useRef(false);

  const load = useCallback(async () => {
    try {
      setInfo(await api.dictate());
      setLoadErr("");
    } catch (e) {
      setLoadErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    if (!linux) return;
    void load();
  }, [linux, load]);

  const action = info?.action ?? null;
  const busyKind = pending?.kind ?? (action?.status === "running" ? (kindOf(action.action) as DictateActionInput["action"]) : null);
  const busy = busyKind != null;

  // Poll while anything is installing/removing; stop as soon as the action is terminal or the card goes.
  useEffect(() => {
    if (!linux || !busy) return;
    void load(); // read at once, then every 1.5 s
    const t = setInterval(() => void load(), DICTATE_POLL_MS);
    return () => clearInterval(t);
  }, [linux, busy, load]);

  const flash = useCallback((text: string) => {
    setNotice(text);
    clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setNotice(null), 6000);
  }, []);
  useEffect(
    () => () => {
      clearTimeout(flashTimer.current);
      clearTimeout(copyTimer.current);
    },
    [],
  );

  // The helper naming our action id means it accepted it; only then may a run outlive the give-up window.
  useEffect(() => {
    if (pending && info?.action?.id === pending.id) seenRef.current = true;
  }, [info, pending]);

  // An action that never shows up must not keep the card busy (and polling every 1.5 s) for ever.
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => {
      if (seenRef.current) return;
      setPending(null);
      setErr("The action didn't report back after 60 seconds. Reload to see what happened.");
    }, DICTATE_PENDING_TIMEOUT_MS);
    return () => clearTimeout(t);
  }, [pending]);

  // Move focus once the target exists, not in the same tick the view is replaced (it would land on <body>).
  useEffect(() => {
    if (!wantFocus.current || !trigger.current) return;
    wantFocus.current = false;
    trigger.current.focus();
  });

  // A pending action that has ended: settle the row editor, the autostart draft and the "Removed" line.
  useEffect(() => {
    const a = info?.action;
    if (!pending || !a || a.id !== pending.id || a.status === "running") return;
    const kind = pending.kind;
    if (a.status === "failed") {
      if (kind === "set_shortcuts" && edit && isShortcutConflict(a.error)) setEdit({ ...edit, step: "conflict" });
      else {
        setEdit(null);
        if (!MAJOR.has(kindOf(a.action))) setErr(a.error ?? "The action didn't finish.");
      }
    } else {
      setEdit(null);
    }
    if (kind === "set_autostart") setAutoDraft(null);
    if (a.status === "done" && kind === "uninstall") {
      flash("Removed");
      wantFocus.current = true; // the Remove row is gone: the Enable button is focused once it renders
    }
    setPending(null);
  }, [info, pending, edit, flash]);

  const post = useCallback(async (body: DictateActionInput): Promise<boolean> => {
    setErr("");
    seenRef.current = false;
    try {
      const { id } = await api.dictateAction(body);
      setPending({ id, kind: body.action });
      return true;
    } catch (e) {
      setPending(null);
      setEdit(null);
      setErr(actionError(e));
      return false;
    }
  }, []);

  if (!linux) return null;

  if (!info) {
    return (
      <section className="card dict" aria-labelledby="h-dict">
        <div className="ch"><h2 id="h-dict">Dictation</h2></div>
        {loadErr ? (
          <div className="boot">
            <span className="bad" role="alert">Couldn't read the dictation state: {loadErr}</span>
            <button type="button" className="btn sm" onClick={() => void load()}>Try again</button>
          </div>
        ) : (
          <div className="hint" aria-busy="true">Checking dictation…</div>
        )}
      </section>
    );
  }

  const installed = !!info.installed;
  const runningApp = !!info.running;
  const actionKind = kindOf(action?.action);
  const majorFail = action?.status === "failed" && MAJOR.has(actionKind);
  const offline = !info.helper.online;
  const autostart = autoDraft ?? info.autostart;
  const target = languageName(info.translate_target);
  const site = info.app_url ? info.app_url.replace(/^https?:\/\//, "") : null;
  const chords = info.shortcuts.dictate && info.shortcuts.translate
    ? `${info.shortcuts.dictate} · ${info.shortcuts.translate}`
    : `${DEFAULT_CHORDS.dictate} · ${DEFAULT_CHORDS.translate}`;

  const view: "installing" | "removing" | "error" | "notset" | "off" | "ready" =
    busyKind === "enable" ? "installing"
      : busyKind === "uninstall" ? "removing"
        : !busy && majorFail ? "error"
          : !installed ? "notset"
            : !runningApp ? "off"
              : "ready";

  const locked = offline || busy;
  // The host helper reports whether KDE's shortcut editor exists; without it the link would be a dead
  // end, so it is disabled and says why instead of sending open_settings.
  const kdeOff = info.kde_settings === false;

  const enable = async () => {
    const body: DictateActionInput = { action: "enable" };
    // A repair keeps the chords the owner already recorded; a fresh install uses the backend defaults.
    if (info.shortcuts.dictate && info.shortcuts.translate) {
      body.shortcuts = { dictate: info.shortcuts.dictate, translate: info.shortcuts.translate };
    }
    await post(body);
  };

  const openRm = () => {
    setRmSettings(false); // the default is "keep my settings" (42i-f)
    setRmOpen(true);
  };

  const retry = async () => {
    if (actionKind === "uninstall") {
      openRm();
      return;
    }
    if (actionKind === "turn_off") await post({ action: "turn_off" });
    else await enable();
  };

  const cancel = () => {
    setRmOpen(false);
    rmBtn.current?.focus();
  };

  const remove = async () => {
    // `remove_settings` is only sent when the owner ticked it (default: keep the config — 42i-f).
    await post(rmSettings ? { action: "uninstall", remove_settings: true } : { action: "uninstall" });
    setRmOpen(false);
  };

  const startRec = (key: ShortcutKey) => {
    setErr("");
    setEdit({ key, step: "recording", chord: "" });
  };

  const cancelRec = () => {
    const key = edit?.key;
    setEdit(null);
    if (key) chgBtns.current[key]?.focus();
  };

  const applyRec = async () => {
    if (!edit || edit.step !== "apply") return;
    const other: ShortcutKey = edit.key === "dictate" ? "translate" : "dictate";
    const otherChord = info.shortcuts[other] ?? DEFAULT_CHORDS[other];
    const pair = edit.key === "dictate"
      ? { dictate: edit.chord, translate: otherChord }
      : { dictate: otherChord, translate: edit.chord };
    await post({ action: "set_shortcuts", shortcuts: pair });
  };

  const onRecKey = (ev: React.KeyboardEvent) => {
    if (!edit) return;
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      cancelRec();
      return;
    }
    if (ev.key === "Tab") return; // keyboard navigation still works
    if (isModifierKey(ev.key)) {
      ev.preventDefault(); // a modifier on its own is not a chord
      return;
    }
    const chord = chordFromKey(ev);
    if (!chord) return;
    ev.preventDefault();
    ev.stopPropagation();
    setEdit({ key: edit.key, step: "apply", chord });
  };

  const toggleAuto = async (ev: React.ChangeEvent<HTMLInputElement>) => {
    const next = ev.target.checked;
    setAutoDraft(next);
    if (!(await post({ action: "set_autostart", autostart: next }))) setAutoDraft(null);
  };

  const copyCommand = async () => {
    try {
      await navigator.clipboard.writeText(COMMAND);
      setCopied(true);
      clearTimeout(copyTimer.current);
      copyTimer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      setErr(`Couldn't copy the command — type it by hand: ${COMMAND}`);
    }
  };

  const steps = (list: DictateStep[], uninstall = false) => (
    <ol className="dsteps" aria-live="polite">
      {list.map((s) => {
        const value = stepValue(s, chords, { uninstall, removeSettings: rmSettings });
        return (
          <li key={s.key} className={`step ${stepTone(s.status)}`}>
            <span className="g" aria-hidden="true">
              {s.status === "done" ? <Tick /> : s.status === "running" ? <span className="spin" /> : s.status === "failed" ? <Warn /> : <Circle />}
            </span>
            {s.label}
            {value && <span className="val">{value}</span>}
            <span className="sr"> ({stepWord(s.status)})</span>
          </li>
        );
      })}
    </ol>
  );

  const row = (title: string, body: React.ReactNode) => (
    <div className="drow">
      <span className="dico"><Mic /></span>
      <div className="dtext">
        <div className="dt1">{title}</div>
        <div className="sub">{body}</div>
      </div>
    </div>
  );

  const links = (
    <>
      <button
        type="button"
        className="link"
        disabled={locked}
        aria-disabled={kdeOff || undefined}
        aria-describedby={kdeOff ? "dict-kde-why" : undefined}
        title={kdeOff ? "Shortcut settings not found on this machine." : undefined}
        onClick={() => {
          if (!locked && !kdeOff) void post({ action: "open_settings" });
        }}
      >
        Open Keyboard Settings
      </button>
      {kdeOff && <span id="dict-kde-why" className="sr">Shortcut settings not found on this machine.</span>}
      <button type="button" className="link" onClick={() => void copyCommand()}>
        {copied ? "Copied" : "Copy command"}
      </button>
      <span className="sr" aria-live="polite">{copied ? "Command copied" : ""}</span>
    </>
  );

  const footer = (left: React.ReactNode, right?: React.ReactNode) => (
    <div className="hint dfoot">
      <span className="m">{left}</span>
      <span className="sp" />
      <span className="lks">{right}</span>
    </div>
  );

  const chordRow = (key: ShortcutKey, label: string) => {
    const stored = info.shortcuts[key];
    const e = edit?.key === key ? edit : null;
    // A conflict keeps the chord the owner just pressed on the row, so Change can be tried again.
    const shown = e && e.step !== "recording" ? e.chord : stored;
    return (
      <>
        <dt>{label}</dt>
        <dd aria-live="polite">
          {e?.step === "recording" ? (
            <>
              <button
                type="button"
                className="recbox"
                autoFocus
                onKeyDown={onRecKey}
                aria-describedby="dict-rec-hint"
                aria-label={`Recording the ${label} shortcut. Press the keys…`}
              >
                <span className="recdot" aria-hidden="true" />Press the keys…
              </button>
              <button type="button" className="btn sm" onClick={cancelRec}>Cancel</button>
              <span id="dict-rec-hint" className="sr">
                Press a shortcut combination, for example Meta+Alt+D. Escape cancels.
              </span>
            </>
          ) : e?.step === "apply" ? (
            <>
              <span className="pill model acc">{e.chord}</span>
              <button type="button" className="btn sm primary" disabled={locked} onClick={() => void applyRec()}>Apply</button>
              <button type="button" className="btn sm" onClick={cancelRec}>Cancel</button>
              <span className="rowhint">Press Apply to save it for this app.</span>
            </>
          ) : (
            <>
              <span className="pill model">{shown ?? "Not set"}</span>
              <button
                type="button"
                className="btn sm"
                ref={(el) => { chgBtns.current[key] = el; }}
                disabled={locked}
                onClick={() => startRec(key)}
              >
                Change
              </button>
              {e?.step === "conflict" && <span className="errline">That combination is taken by KWin — try another.</span>}
            </>
          )}
        </dd>
      </>
    );
  };

  const chip =
    view === "installing" ? { tone: "warn", text: "Installing…" }
      : view === "removing" ? { tone: "warn", text: "Removing…" }
        : view === "ready" ? { tone: "ok", text: "Ready" }
          : view === "off" ? { tone: "idle", text: "Off" }
            : view === "error" ? { tone: "bad", text: "Error" }
              : { tone: "neutral", text: "Not set up" };

  const enableBtn = (
    <button type="button" className="btn sm primary" ref={trigger} disabled={locked} onClick={() => void enable()}>
      Enable dictation
    </button>
  );

  const headActions =
    view === "installing" || view === "removing" ? null
      : view === "ready" ? (
        <>
          <button type="button" className="btn sm primary" disabled={locked} onClick={() => void post({ action: "open" })}>Open app</button>
          <button type="button" className="btn sm ghost danger" disabled={locked} onClick={() => void post({ action: "turn_off" })}>Turn off</button>
        </>
      ) : view === "error" ? (
        <button type="button" className="btn sm primary" ref={trigger} disabled={locked} onClick={() => void retry()}>Retry</button>
      ) : enableBtn;

  const offlineNote = offline && (
    <div className="offline" role="status">
      <span className="pill neutral">Host helper offline</span>
      <span className="sub">Run <code>make up</code> to enable installing dictation from here.</span>
    </div>
  );

  const errLine = err && <div className="perr flat" role="alert">{err}</div>;

  return (
    <section className="card dict" aria-labelledby="h-dict" aria-busy={busy || undefined}>
      <div className="ch">
        <h2 id="h-dict">Dictation</h2>
        <span className="end">
          <span className={`pill ${chip.tone}`}>{chip.text}</span>
          {headActions}
        </span>
      </div>

      {offlineNote}

      {view === "notset" && (
        <>
          {row("Whisper Dictate", "Dictate anywhere on this desktop — press a shortcut, speak, the text is typed where you are.")}
          {reveal && (
            <ol className="dsteps plan">
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Whisper Dictate app<span className="val">~/.local/bin</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Application menu entry<span className="val">whisper-dictate.desktop</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Shortcuts<span className="val">{chords}</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Autostart<span className="val">with the session</span></li>
            </ol>
          )}
          {notice && <div className="fbar" role="status"><span className="msg ok">{notice}</span></div>}
          {errLine}
          {footer(
            "Nothing is downloaded — the app ships with Whisper ASR.",
            <button type="button" className="link" aria-expanded={reveal} onClick={() => setReveal((r) => !r)}>
              {reveal ? "Hide" : "What gets installed"}
            </button>,
          )}
        </>
      )}

      {view === "installing" && (
        <>
          {row("Whisper Dictate", "Installing for this desktop. This takes a few seconds.")}
          {steps(action?.steps ?? [])}
          {footer("Keep this tab open until it finishes.")}
        </>
      )}

      {view === "removing" && (
        <>
          {row("Whisper Dictate", "Removing it from this desktop. This takes a few seconds.")}
          {steps(action?.steps ?? [], true)}
          {footer("Keep this tab open until it finishes.")}
        </>
      )}

      {view === "error" && (
        <>
          {row("Whisper Dictate", action?.error ? withPaths(action.error) : "The action didn't finish. Try again.")}
          {steps(action?.steps ?? [], actionKind === "uninstall")}
          {footer("Shortcuts still work if you set them by hand.", links)}
        </>
      )}

      {(view === "ready" || view === "off") && (
        <>
          <dl className="kv">
            {chordRow("dictate", "Dictate")}
            {chordRow("translate", `Translate → ${target}`)}
            <dt><label htmlFor="dict-auto">Autostart</label></dt>
            <dd>
              <span className="chk">
                <input id="dict-auto" type="checkbox" checked={autostart} disabled={locked} onChange={(e) => void toggleAuto(e)} />
                <span aria-hidden="true">{autostart ? "On" : "Off"}</span>
              </span>
              <span className="sub">starts with the session</span>
            </dd>
          </dl>

          <dl className="kv dict-rm">
            <dt>Uninstall</dt>
            <dd>
              <div className="rmrow">
                <span className="sub">Removes the app, its menu entry, the two shortcuts and autostart. Your settings are kept unless you tick the box.</span>
                <button
                  type="button"
                  className="btn sm ghost danger"
                  ref={rmBtn}
                  disabled={locked}
                  aria-expanded={rmOpen}
                  aria-controls="dict-rm"
                  onClick={() => (rmOpen ? cancel() : openRm())}
                >
                  Remove dictation…
                </button>
              </div>
            </dd>
          </dl>

          {rmOpen && (
            <div
              className="confirm dict-rmc"
              id="dict-rm"
              role="alertdialog"
              aria-labelledby="dict-rm-t"
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  cancel();
                }
              }}
            >
              <div className="rmbody">
                <p id="dict-rm-t">
                  <b>Remove Whisper Dictate?</b>{" "}
                  This removes the app, its menu entry, the two shortcuts and autostart. Your settings are kept unless you tick the box.
                </p>
                <label className="chk">
                  <input type="checkbox" checked={rmSettings} onChange={(e) => setRmSettings(e.target.checked)} />
                  Also delete my settings
                </label>
              </div>
              <div className="cbtns">
                <button type="button" className="btn sm" autoFocus onClick={cancel}>Cancel</button>
                <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void remove()}>
                  {busy ? "Removing…" : "Remove"}
                </button>
              </div>
            </div>
          )}

          {errLine}
          {footer(
            [info.version ? `Whisper Dictate ${info.version}` : "Whisper Dictate", runningApp ? "running" : "installed, not running", site ?? ""]
              .filter(Boolean)
              .join(" · "),
            links,
          )}
        </>
      )}
    </section>
  );
}
