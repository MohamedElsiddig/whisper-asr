import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError } from "../api/client";
import type { Connector, ConnectorKind, Note, NoteSendBody } from "../api/types";
import { fmtTimeHM, plural } from "../lib/format";
import { hrefFor } from "../lib/router";
import { Icon } from "./Icons";
import { day, notesError } from "./NoteBar";
import { codeOf, refText } from "./NoteSummary";
import { useDialogKeys } from "./Speakers";

export const SERVICE: Record<ConnectorKind, string> = { slack_webhook: "Slack", github: "GitHub", linear: "Linear" };
const isIssues = (k: ConnectorKind) => k === "github" || k === "linear";
/** `#142` from a GitHub issue URL, `ENG-88` from a Linear one. */
export const linkLabel = (u: string) => {
  const m = u.match(/\/issues\/(\d+)/) ?? u.match(/\/issue\/([A-Za-z0-9]+-\d+)/);
  return m ? (/^\d+$/.test(m[1]) ? `#${m[1]}` : m[1]) : "link";
};
/** 8+ chars of [a-z0-9] (randomUUID needs a secure context; the console is often plain http on the LAN). */
const newSendId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 10);

type Item = { text: string; ref: string };
const TODO = /^\s*[-*]\s+\[ \]\s+(\S.*?)\s*$/;
const REF = /\s*(\[(?:P\d+ )?\d{1,2}:\d{2}(?::\d{2})?\])$/;
/** My to-dos = the body's open `- [ ]` lines; a trailing `[mm:ss]` is the ref. */
export const todosOf = (body: string): Item[] =>
  body.split("\n").flatMap((l) => {
    const t = l.match(TODO)?.[1];
    if (!t) return [];
    const m = t.match(REF);
    return [{ text: m ? t.slice(0, m.index).trim() : t, ref: m ? ` ${m[1]}` : "" }];
  });

type What = "summary" | "todos" | "next_steps";
type Issue = { title: string; body: string };
type Made = { url: string; title: string };
type St =
  | { k: "sending" }
  | { k: "sent"; at: string; made: Made[] }
  | { k: "partial"; made: Made[]; left: Issue[]; firstFail: { title: string; code: string } }
  | { k: "failed"; text: string; known: boolean }
  | null;

/** #92-2 (approved 17 Nov): Send · <note> — the exact payload, one explicit click, the result. Nothing else sends. */
export function SendDialog({ note, onClose, onSent }: { note: Note; onClose: () => void; onSent: () => void }) {
  const dlg = useRef<HTMLDivElement>(null);
  const [cons, setCons] = useState<Connector[] | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [cid, setCid] = useState("");
  const [repo, setRepo] = useState("");
  const sd = note.summary_detail?.status === "done" ? note.summary_detail : null;
  const todos = todosOf(note.body);
  const steps: Item[] = (sd?.next_steps ?? []).map((x) => ({ text: `${x.owner ? `${x.owner} — ` : ""}${x.text}`, ref: refText(x, note) }));
  const head = `*${note.title}* · ${day(note.created_at)}`;
  const ar = note.lang === "ar";
  const message = (w: What) =>
    w === "summary"
      ? [head, sd?.purpose].filter(Boolean).join("\n") + (steps.length ? `\n\n*${ar ? "الخطوات التالية" : "Next steps"}*\n${steps.map((s) => `• ${s.text}`).join("\n")}` : "")
      : `${head}\n\n*${ar ? "مهامي" : "My to-dos"}*\n${todos.map((t) => `• ${t.text}${t.ref}`).join("\n")}`;
  const rowsOf = (w: What) => (w === "todos" ? todos : steps).map((x) => ({ x, title: x.text, on: true }));
  const [what, setWhat] = useState<What>(sd ? "summary" : "todos");
  const [from, setFrom] = useState<What>(todos.length || !steps.length ? "todos" : "next_steps");
  const [msg, setMsg] = useState(() => message(what));
  const [rows, setRows] = useState(() => rowsOf(from));
  const [st, setSt] = useState<St>(null);
  const sendId = useRef(newSendId());

  useEffect(() => {
    const back = document.activeElement as HTMLElement | null;
    return () => back?.focus();
  }, []);
  const close = () => !busy && onClose(); // closing mid-send loses the result, and a reopen posts again with a new id
  useDialogKeys(dlg, close);
  useEffect(() => {
    api.connectors().then((cs) => {
      setCons(cs);
      const c = cs.find((x) => x.enabled && (x.kind !== "linear" || !!x.config.team_id));
      setCid(c?.id ?? "");
      setRepo(c?.config.repos?.[0] ?? "");
    }, (e) => setLoadErr(notesError(e)));
  }, []);

  const con = cons?.find((c) => c.id === cid);
  const svc = con ? SERVICE[con.kind] : "";
  const issues = !!con && isIssues(con.kind);
  const target = con?.kind === "github" ? repo : con?.kind === "linear" ? (con.config.team_id ?? "") : "";
  const where = target || con?.label || "";
  const ticked = rows.filter((r) => r.on);
  const busy = st?.k === "sending";
  const locked = busy || st?.k === "sent" || st?.k === "partial";
  const edit = () => st?.k === "failed" && setSt(null);
  const issueOf = (r: (typeof rows)[number]): Issue => ({ title: r.title, body: `${r.x.text}${r.x.ref}\n\nFrom the note “${note.title}”` });

  const failText = (e: unknown) => {
    const code = codeOf(e) ?? "";
    const status = e instanceof ApiError ? (e.body as { service_status?: number } | null)?.service_status : undefined;
    if (code === "send_failed" && !status) return { text: `${svc} didn't answer — check ${where} before trying again, it may have arrived.`, known: false };
    const t: Record<string, string> = {
      send_failed: `${svc} answered ${status}${status === 404 && con?.kind === "slack_webhook" ? ": this webhook was removed" : ""}.`,
      secret_rejected: `${svc} rejected the saved ${con?.kind === "slack_webhook" ? "webhook" : con?.kind === "linear" ? "key" : "token"} — check it in Connectors.`,
      connector_off: "this connector is switched off — turn it on in Connectors.",
      target_not_allowed: `${where} isn't in this connector's list any more.`,
      too_long: "it's over the limit — a message is up to 4 000 characters, an issue title up to 256.",
    };
    return { text: t[code] ?? notesError(e), known: true };
  };
  const failWhy = (code: string) =>
    code === "secret_rejected" ? `${svc} refused the token, it can't write issues in ${where}.` : code === "send_failed" ? `${svc} didn't take it.` : `${svc} answered ${code}.`;

  /** One POST; `list` = the issues to (re)create, `prev` = links already made by an earlier partial run. */
  const send = async (list: Issue[] | null, prev: Made[] = []) => {
    if (!con) return;
    setSt({ k: "sending" });
    const body: NoteSendBody = list
      ? { connector_id: con.id, client_send_id: sendId.current, target, issues: list, what: from }
      : { connector_id: con.id, client_send_id: sendId.current, target, message: msg, what };
    const n = what === "summary" ? steps.length : todos.length;
    if (!list && n) body.items = Math.min(n, 100);
    try {
      const r = await api.sendNote(note.id, body);
      const bad = new Map(r.failed.map((f) => [f.index, f.code]));
      const made = [...prev, ...(list ?? []).filter((_, i) => !bad.has(i)).map((it, j) => ({ url: r.urls[j], title: it.title }))];
      if (r.status === "partial" && list) {
        const left = list.filter((_, i) => bad.has(i));
        const i0 = r.failed[0]?.index ?? 0;
        setSt({ k: "partial", made, left, firstFail: { title: list[i0]?.title ?? "", code: bad.get(i0) ?? "" } });
      } else setSt({ k: "sent", at: new Date().toISOString(), made });
      onSent();
    } catch (e) {
      setSt({ k: "failed", ...failText(e) });
    }
  };
  const retryLeft = (s: Extract<St, { k: "partial" }>) => {
    sendId.current = newSendId(); // the first id answers its partial result again; the rest is a new send
    void send(s.left, s.made);
  };
  const go = () => void send(issues ? ticked.map(issueOf) : null);
  const btnLabel = issues ? `Create ${plural(ticked.length, "issue")}` : `Send to ${svc}`;
  const canSend = !!con && (issues ? ticked.length > 0 && ticked.length <= 20 && ticked.every((r) => r.title.trim()) && (con.kind !== "github" || !!repo) : !!msg.trim());

  const seg = (id: string, label: string, opts: [What, string, number | null, boolean][], val: What, set: (w: What) => void) => (
    <div className="nd-row">
      <span className="lab" id={id}>{label}</span>
      <span className="seg" role="group" aria-labelledby={id}>
        {opts.map(([w, l, n, off]) => (
          <button key={w} type="button" aria-pressed={val === w} disabled={locked || off} onClick={() => (set(w), setSt(null))}>{l}{n != null && ` · ${n}`}</button>
        ))}
      </span>
    </div>
  );
  const links = (made: Made[], titles: boolean) => made.map((m) => (
    <li key={m.url}><a href={m.url} target="_blank" rel="noopener noreferrer">{linkLabel(m.url)}{titles && ` ${m.title}`} ↗</a></li>
  ));

  let body;
  if (loadErr) body = <div className="spstrip bad" role="alert"><Icon name="alert" /><span><b>Couldn't load the connectors</b> — {loadErr}</span></div>;
  else if (!cons) body = <p className="nt-sub">Loading connectors…</p>;
  else if (!cons.length)
    body = (
      <div className="sempty">
        <div className="ic"><Icon name="ext" /></div>
        <h3>No connectors yet</h3>
        <p>Add a Slack webhook, GitHub or Linear in System → Connections → Connectors. You'll see exactly what goes before anything is sent.</p>
        <p className="nb-add"><a className="btn primary" href={hrefFor.systemSection("connectors")} onClick={onClose}>Open Connectors</a></p>
      </div>
    );
  else
    body = (
      <>
        <div className="nd-row">
          <span className="lab" id="nd-to">To</span>
          <span className="nd-issues-to">
            <select className="sel" aria-labelledby="nd-to" autoFocus value={cid} disabled={locked}
              onChange={(e) => { const c = cons.find((x) => x.id === e.target.value); setCid(e.target.value); setRepo(c?.config.repos?.[0] ?? ""); setSt(null); }}>
              {!cid && <option value="">Pick a connector</option>}
              {cons.map((c) => {
                const noTeam = c.kind === "linear" && !c.config.team_id;
                return <option key={c.id} value={c.id} disabled={!c.enabled || noTeam}>{c.label} · {!c.enabled ? "off" : noTeam ? "pick a team in Connectors" : SERVICE[c.kind]}</option>;
              })}
            </select>
            {con?.kind === "github" && (
              <select className="sel" aria-label="Repo" value={repo} disabled={locked} onChange={(e) => (setRepo(e.target.value), setSt(null))}>
                {(con.config.repos ?? []).map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            )}
          </span>
        </div>
        {issues ? (
          <>
            {seg("nd-from", "From", [["todos", "My to-dos", todos.length, !todos.length], ["next_steps", "Next steps", steps.length, !steps.length]], from, (w) => (setFrom(w), setRows(rowsOf(w))))}
            <div className="nd-row al-start" role="group" aria-labelledby="nd-is">
              <span className="lab" id="nd-is">Issues</span>
              <div className="nd-issues">
                {rows.length === 0 && <span className="nt-sub">Nothing to create — no {from === "todos" ? "open to-dos in your notes" : "next steps in the summary"}.</span>}
                {rows.map((r, i) => (
                  <div key={i}>
                    <label className="nd-ck">
                      <input type="checkbox" checked={r.on} disabled={locked} aria-label={`Create issue ${i + 1}`}
                        onChange={(e) => (setRows(rows.map((x, j) => (j === i ? { ...x, on: e.target.checked } : x))), edit())} />
                      <span className="field">
                        <input dir="auto" value={r.title} maxLength={256} disabled={locked} aria-label={`Issue ${i + 1} title`}
                          onChange={(e) => (setRows(rows.map((x, j) => (j === i ? { ...x, title: e.target.value } : x))), edit())} />
                      </span>
                    </label>
                    <div className="sub">body: this {from === "todos" ? "to-do" : "next step"}{r.x.ref && ` ·${r.x.ref}`} · note “{note.title}”</div>
                  </div>
                ))}
              </div>
            </div>
          </>
        ) : (
          <>
            {seg("nd-wh", "What", [["summary", "Summary + next steps", null, !sd], ["todos", "My to-dos", todos.length, !todos.length]], what, (w) => (setWhat(w), setMsg(message(w))))}
            <div className="nd-row al-start">
              <span className="lab" id="nd-pv">Message</span>
              <textarea dir="auto" className="nd-ta nd-issues-pv" aria-labelledby="nd-pv" aria-describedby="nd-cnt" spellCheck maxLength={4000} value={msg} disabled={locked}
                onChange={(e) => (setMsg(e.target.value), edit())} />
            </div>
            <span className="nd-issues-cnt" id="nd-cnt">{msg.length} / 4 000 · what you see is exactly what's sent</span>
          </>
        )}
        {con && (
          <p className="nd-nosend nd-issues-out">
            <Icon name="up" />
            {issues
              ? `${ticked.length === 1 ? "This 1 issue leaves" : `These ${ticked.length} issues leave`} this machine for ${svc} (${where}). The transcript and audio stay here.`
              : `This text leaves this machine for ${svc} (${where}). The transcript and audio stay here.`}
          </p>
        )}
        <div aria-live="polite">
          {st?.k === "sending" && (
            <div className="spstrip nd-issues-st"><span className="spin" aria-hidden="true" /><span><b>{issues ? `Creating ${plural(ticked.length, "issue")}…` : `Sending to ${svc}…`}</b>{issues && ` in ${where}`}</span></div>
          )}
          {st?.k === "sent" && (
            <div className="spstrip ok nd-issues-st">
              <Icon name="check" />
              {issues ? (
                <span><b>{plural(st.made.length, "issue")} created in {where}</b><ul className="nd-issues-res">{links(st.made, true)}</ul></span>
              ) : (
                <span><b>Posted to {where}</b> · {fmtTimeHM(st.at)}{con?.kind === "slack_webhook" && <span className="muted"> — a Slack webhook gives no link to the message.</span>}</span>
              )}
            </div>
          )}
          {st?.k === "partial" && (
            <div className="spstrip amb nd-issues-st">
              <Icon name="alert" />
              <span>
                <b>{st.made.length} of {st.made.length + st.left.length} created</b>
                {st.made.length > 0 && <> — {st.made.map((m, i) => <span key={m.url}>{i > 0 && " "}<a href={m.url} target="_blank" rel="noopener noreferrer">{linkLabel(m.url)} ↗</a></span>)}</>}. “{st.firstFail.title}” failed: {failWhy(st.firstFail.code)}
              </span>
              <span className="end"><button type="button" className="btn sm" onClick={() => retryLeft(st)}>Try the {st.left.length} left</button></span>
            </div>
          )}
        </div>
        {st?.k === "failed" && (
          <div className="spstrip bad nd-issues-st" role="alert">
            <Icon name="alert" />
            <span><b>Couldn't send</b> — {st.text}{st.known && " Nothing was posted."}</span>
            <span className="end"><button type="button" className="btn sm" onClick={go}>Try again</button></span>
          </div>
        )}
      </>
    );

  const done = st?.k === "sent" || st?.k === "partial";
  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={(e) => (e.preventDefault(), close())} />
      <div className="li-dlg nd-dlg" role="dialog" aria-modal="true" aria-labelledby="nd-send-h" ref={dlg}>
        <div className="lh">
          <h3 id="nd-send-h">Send · <bdi>{note.title}</bdi></h3>
          <button type="button" className="iconbtn" aria-label="Close" disabled={busy} onClick={close}><Icon name="x" /></button>
        </div>
        <div className="lb">{body}</div>
        {cons && cons.length > 0 && (
          <div className="lf">
            {done ? (
              <><span className="sp" /><button type="button" className="btn primary" onClick={onClose}>Done</button></>
            ) : (
              <>
                {st?.k === "failed" && <a className="btn ghost" href={hrefFor.systemSection("connectors")} onClick={onClose}>Open Connectors</a>}
                <span className="sp" />
                <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
                <button type="button" className="btn primary" disabled={busy || !canSend || st?.k === "failed"} onClick={go}>
                  {busy ? <span className="spin" aria-hidden="true" /> : <Icon name="ext" />}{btnLabel}
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </>,
    document.body,
  );
}
