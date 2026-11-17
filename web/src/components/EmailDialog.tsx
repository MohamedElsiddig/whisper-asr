import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import type { Note, NoteEmail, TextModelState } from "../api/types";
import { copyText } from "../lib/clipboard";
import { CloudIcon } from "./Cloud";
import { Icon } from "./Icons";
import { codeOf, refusal, TEXT_MODEL } from "./NoteSummary";
import { useDialogKeys } from "./Speakers";

type Tone = "formal" | "casual";

// One plain address: no spaces, CR/LF, `<>`, comma or semicolon; a dotted host name, so `a@b.c?bcc=x` is refused.
// shortcut: ASCII host names only (an IDN host is refused), widen when someone mails one.
const ADDR = /^[^\s@<>,;"()\\]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;

/** The To field as the contract's `to`: ≤ 20 entries, each ≤ 254 chars, one plain address (else 422 bad_recipient). */
export function parseTo(raw: string): { to: string[]; error: string | null } {
  const to = raw.split(/[\s,;]+/).filter(Boolean);
  const bad = to.find((a) => a.length > 254 || !ADDR.test(a));
  if (bad !== undefined) return { to, error: `“${bad.length > 60 ? bad.slice(0, 60) + "…" : bad}” isn't one plain email address.` };
  return { to, error: to.length > 20 ? "Up to 20 addresses." : null };
}

export const MAIL_MAX = 1800;
/**
 * Open in mail app / Gmail. PATCH /email takes no `to`, so the links are built here from what is on screen, with the
 * contract's rules: every part percent-encoded, a fixed Gmail host, none over 1 800 chars (Copy only). A subject is one
 * line: its CR/LF are removed.
 */
/** Opens a mail link the way a user click would (a temporary <a>): no page reload, no window.open. */
function follow(href: string, newTab = false) {
  const a = Object.assign(document.createElement("a"), { href, ...(newTab ? { target: "_blank", rel: "noopener" } : {}) });
  a.click();
}

export function mailLinks(to: string[], subject: string, body: string): { mailto: string; gmail: string } | null {
  const e = encodeURIComponent;
  subject = subject.replace(/[\r\n]+/g, " ");
  const mailto = `mailto:${to.map(e).join(",")}?subject=${e(subject)}&body=${e(body)}`;
  if (mailto.length > MAIL_MAX) return null;
  return { mailto, gmail: `https://mail.google.com/mail/?view=cm&fs=1&to=${e(to.join(","))}&su=${e(subject)}&body=${e(body)}` };
}

/** 79-6 A (owner, 11 Nov): the follow-up email draft. Nothing is ever sent by the app (the contract has no send route). */
export function EmailDialog({ note, onClose }: { note: Note; onClose: () => void }) {
  const dlg = useRef<HTMLDivElement>(null);
  const [mail, setMail] = useState<NoteEmail | null>(note.email);
  const [tone, setTone] = useState<Tone>(note.email?.tone ?? "formal");
  const [subject, setSubject] = useState(note.email?.subject ?? "");
  const [body, setBody] = useState(note.email?.body ?? "");
  const [toRaw, setToRaw] = useState(""); // never filled by the app
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<ReturnType<typeof refusal> | null>(null);
  const [copied, setCopied] = useState(false);
  const [tm, setTm] = useState<TextModelState | null>(null);
  const [stalled, setStalled] = useState(false);
  const since = useRef(Date.now());
  const { to, error: toErr } = parseTo(toRaw);
  const running = mail?.status === "running";

  /** A finished draft fills the fields; a running one leaves them alone. */
  const take = (e: NoteEmail | null) => {
    setMail(e);
    if (e && e.status !== "running") (setSubject(e.subject), setBody(e.body));
  };
  const write = async (t: Tone) => {
    if (toErr) return;
    await save(); // the owner's edits are stored before a rewrite replaces them
    setBusy(true);
    setRefused(null);
    setStalled(false);
    since.current = Date.now();
    try {
      take(await api.writeNoteEmail(note.id, { tone: t, ...(to.length ? { to } : {}) }));
      setTone(t); // only once the server took it: a refused rewrite keeps the draft's tone
    } catch (e) {
      // another tab is writing it: poll
      if (codeOf(e) === "running") setMail((m) => ({ ...m, status: "running" }) as NoteEmail);
      else {
        const r = refusal(e);
        setRefused(codeOf(e) === "too_long" ? { ...r, text: "This note is too long to write an email from — write its summary first." } : r);
      }
    }
    setBusy(false);
  };
  /** The owner's edits are kept on the server (PATCH) when a field loses focus and when the dialog closes. */
  const save = async () => {
    if (!mail || mail.status !== "done" || (subject === mail.subject && body === mail.body)) return;
    try {
      setMail(await api.patchNoteEmail(note.id, { subject, body }));
    } catch (e) {
      setRefused(refusal(e));
    }
  };
  const close = () => {
    // shortcut: the save on close is fire-and-forget (a failed PATCH is not shown once the dialog is gone), add a toast if it bites.
    void save();
    onClose();
  };
  useEffect(() => {
    const back = document.activeElement as HTMLElement | null;
    return () => back?.focus();
  }, []);
  useDialogKeys(dlg, close);
  useEffect(() => {
    api.textModel().then(setTm, () => {}); // the cloud line, as the summary shows it
    if (!note.email) void write("formal");
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // Poll the note 1 s while the draft is written (there is no GET /email); a failed read tries again.
  // shortcut: polling stops after 2 min with a "still writing" line, rely on the `notes` topic if drafts get slower.
  useEffect(() => {
    if (!running) return;
    if (Date.now() - since.current > 120_000) return setStalled(true);
    const t = setTimeout(() => api.note(note.id).then((n) => take(n.email), () => setMail((m) => m && { ...m })), 1000);
    return () => clearTimeout(t);
  }, [mail]); // eslint-disable-line react-hooks/exhaustive-deps

  const links = mailLinks(to, subject, body);
  const ready = !!mail && !running && !!body;
  const copy = async () => {
    setCopied(await copyText(`Subject: ${subject}\n\n${body}`));
    setTimeout(() => setCopied(false), 1500);
  };

  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={(e) => (e.preventDefault(), close())} />
      <div className="li-dlg nd-dlg" role="dialog" aria-modal="true" aria-labelledby="nd-em" ref={dlg}>
        <div className="lh">
          <h3 id="nd-em">Follow-up email</h3>
          <span className="nt-sub">from the AI summary{mail?.cloud ? ` · cloud${mail.provider ? ` · ${mail.provider}` : ""}` : ""}</span>
          <button type="button" className="iconbtn" aria-label="Close" onClick={close}><Icon name="x" /></button>
        </div>
        <div className="lb">
          <div className="nd-row">
            <span className="lab" id="nd-tone">Tone</span>
            <span className="seg" role="group" aria-labelledby="nd-tone">
              {(["formal", "casual"] as const).map((t) => (
                <button key={t} type="button" aria-pressed={tone === t} disabled={busy || running || !!toErr} onClick={() => tone !== t && void write(t)}>
                  {t === "formal" ? "Formal" : "Casual"}
                </button>
              ))}
            </span>
          </div>
          <div className="nd-row">
            <label className="lab" htmlFor="nd-to">To</label>
            <input id="nd-to" className="nch-in" type="text" inputMode="email" autoComplete="off" spellCheck={false} value={toRaw}
              placeholder="Add addresses — optional, the app never fills them" aria-invalid={!!toErr} aria-describedby={toErr ? "nd-to-err" : undefined}
              onChange={(e) => setToRaw(e.target.value)} />
          </div>
          {toErr && <p className="nd-err" id="nd-to-err" role="alert">{toErr}</p>}
          <div className="nd-row">
            <label className="lab" htmlFor="nd-su">Subject</label>
            <input id="nd-su" className="nch-in" type="text" maxLength={200} dir="auto" value={subject} disabled={running} onChange={(e) => setSubject(e.target.value)} onBlur={() => !busy && void save()} />
          </div>
          {running ? (
            <div className="nd-ta nd-wr" aria-live="polite"><span className="nt-chip">Writing the draft…</span></div>
          ) : (
            <textarea className="nd-ta" aria-label="Email body" maxLength={6000} dir="auto" value={body} onChange={(e) => setBody(e.target.value)} onBlur={() => !busy && void save()} />
          )}
          {tm?.source === "cloud" && (
            <p className="hint2">
              <CloudIcon className="i nsum-ci" />{" "}
              {tm.cloud_allowed ? "Cloud text model: the transcript text leaves this machine." : "Cloud text model: sending text to the cloud is off — turn it on in System → Text model."}
            </p>
          )}
          {stalled && running && <div className="spstrip" role="status"><Icon name="alert" /><span>Still writing the draft — close this and open it again in a moment.</span></div>}
          {mail?.status === "failed" && !refused && (
            <div className="spstrip bad" role="alert">
              <Icon name="alert" /><span>{mail.error?.detail || "The draft couldn't be written."}</span>
              <button type="button" className="btn sm" disabled={busy} onClick={() => void write(tone)}>Try again</button>
            </div>
          )}
          {refused && (
            <div className="spstrip bad" role="alert">
              <Icon name="alert" /><span>{refused.text}</span>
              {refused.err.code === "cloud_off" || refused.err.code === "no_text_model" ? <a className="btn sm" href={TEXT_MODEL}>Open System → Text model</a>
                : <button type="button" className="btn sm" disabled={busy || !!toErr} onClick={() => void write(tone)}>Try again</button>}
            </div>
          )}
          {ready && !links && (
            <div className="spstrip" role="status"><Icon name="alert" /><span>Too long for a mail link — use <b>Copy</b> and paste it into your mail.</span></div>
          )}
          <p className="nd-nosend"><Icon name="check" />Nothing is sent by this app — you send it from your own mail.</p>
        </div>
        <div className="lf">
          <button type="button" className="btn" disabled={busy || running || !!toErr} onClick={() => void write(tone)}><Icon name="restart" />Rewrite</button>
          <span className="sp" />
          <button type="button" className="btn" disabled={!ready || !links || !!toErr} onClick={() => links && follow(links.mailto)}>Open in mail app</button>
          <button type="button" className="btn" disabled={!ready || !links || !!toErr} onClick={() => links && follow(links.gmail, true)}>Open in Gmail ↗</button>
          <button type="button" className="btn primary" disabled={!ready} onClick={() => void copy()}><Icon name="copy" />{copied ? "Copied" : "Copy"}</button>
        </div>
      </div>
    </>,
    document.body,
  );
}
