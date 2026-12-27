import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { useChange } from "../api/changes";
import type { Note, NoteFlag, NoteSummary as Summary, StaleReason, SummaryRef, TextModelState } from "../api/types";
import { copyText } from "../lib/clipboard";
import { saveBlob } from "../lib/download";
import { fmtChip, fmtDate, fmtTimeHM, plural } from "../lib/format";
import { hrefFor } from "../lib/router";
import { CloudIcon } from "./Cloud";
import { EmailDialog } from "./EmailDialog";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { Icon } from "./Icons";
import { dirOf, notesError } from "./NoteBar";
import { SkeletonRows } from "./SysStates";

type Lang = "auto" | "en";
type Err = { code: string; detail: string };

const FLAG: Record<NoteFlag, string> = {
  numbers_unchecked: "numbers not checked",
  owner_dropped: "an owner removed — not named in the recording",
  cite_dropped: "a time link removed — not in the recording",
  truncated: "too long — the end was left out",
  uncited: "some points have no time link",
};
const HEAD = {
  en: ["AI summary", "Purpose", "Key subjects", "Major outcomes / decisions", "Immediate next steps", "Discussion"],
  ar: ["ملخّص بالذكاء الاصطناعي", "الغرض", "المواضيع الرئيسية", "النتائج والقرارات", "الخطوات التالية", "النقاش"],
};
export const TEXT_MODEL = hrefFor.systemSection("text-model");

export const codeOf = (e: unknown) => (e instanceof ApiError ? ((e.body as { code?: string } | null)?.code ?? null) : null);
const hasContent = (s: Summary) => !!(s.purpose || s.subjects.length || s.outcomes.length || s.next_steps.length || s.discussion.length);
const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

/** "from your notes, 2 marks and the 18 min transcript" / "… and 2 parts (24 min)" (79-4, #82-4). */
function inputsLine(s: Summary): string {
  const min = Math.max(1, Math.round(s.inputs.audio_sec / 60));
  const xs = [
    s.inputs.notes ? "your notes" : "",
    s.inputs.marks ? plural(s.inputs.marks, "mark") : "",
    s.inputs.parts > 1 ? `${s.inputs.parts} parts (${min} min)` : s.inputs.parts === 1 ? `the ${min} min transcript` : "",
  ].filter(Boolean);
  return xs.length ? `from ${list(xs)}` : "";
}

function staleLine(s: Summary, note: Note | null): string {
  const jobs = note?.jobs ?? [];
  const why = (r: StaleReason) => {
    if (r === "notes") return `your notes changed since this summary (${fmtTimeHM(s.created_at)})`;
    if (r === "transcript") return "the transcript was edited since this summary";
    if (r === "part_removed") return "a part was removed from this note — the summary still mentions it";
    const added = jobs.slice(s.inputs.parts);
    const covers = s.inputs.parts === 1 ? "part 1 only" : `parts 1–${s.inputs.parts} only`;
    return added.length === 1 && s.inputs.parts > 0
      ? `Part ${added[0].n} was added at ${fmtTimeHM(added[0].created_at)} — this summary covers ${covers}`
      : "a part was added — this summary doesn't cover it";
  };
  return s.stale_reasons.map(why).join("; ") || "something changed since this summary";
}

function failLine(e: Err): string {
  return e.detail || (e.code === "bad_summary" || e.code === "bad_structure" ? "The new summary didn't pass its checks." : "The summary couldn't be written.");
}

/** What a refused POST means for the owner (contract "AI summary" errors; #81 names the place: System → Text model). */
export function refusal(e: unknown): { err: Err; text: string } {
  const code = codeOf(e) ?? "";
  const err = { code, detail: e instanceof ApiError ? (e.detail ?? e.message) : "" };
  const text: Record<string, string> = {
    cloud_off: "Your text model is a Cloud model and sending text to the cloud is off. Turn it on, or pick a local model, in System → Text model.",
    busy: "Two note AI runs are already going — try again in a moment.",
    empty_note: "Nothing to summarise yet — write some notes or add a recording first.",
    too_long: "This is too long to summarise (more than 60 parts).",
    no_text_model: "No text model yet — set one up in System → Text model.",
  };
  return { err, text: text[code] ?? notesError(e) };
}

/** A part-qualified time ref: `00:09`, `P1 00:09` when the note has 2+ parts, a grey chip when its part was removed. */
export function TimeRef({ r, note }: { r: Pick<SummaryRef, "t" | "job_id">; note: Pick<Note, "jobs"> | null }) {
  if (r.t == null || !r.job_id) return null;
  const jobs = note?.jobs ?? [];
  const part = jobs.find((j) => j.id === r.job_id);
  if (jobs.length && !part) return <span className="nt-chip">part removed</span>;
  const multi = jobs.length > 1 && part;
  const label = multi ? `P${part.n} ${fmtChip(r.t)}` : fmtChip(r.t);
  return <a className="nt-t" href={hrefFor.job(r.job_id, r.t)} aria-label={`Play ${multi ? `part ${part.n} ` : ""}from ${fmtChip(r.t)}`} dir="ltr">{label}</a>;
}

export const refText = (r: SummaryRef, note: Note | null) => {
  if (r.t == null || !r.job_id) return "";
  const jobs = note?.jobs ?? [];
  const part = jobs.find((j) => j.id === r.job_id);
  return ` [${jobs.length > 1 && part ? `P${part.n} ` : ""}${fmtChip(r.t)}]`;
};
/** The five sections as text: one per section for its Copy, all of them for Copy ▾. */
function sections(s: Summary, note: Note | null, h: string[]): [string, string][] {
  const bullets = (xs: string[]) => xs.map((x) => `- ${x}`).join("\n");
  return [
    [h[1], s.purpose],
    [h[2], bullets(s.subjects)],
    [h[3], bullets(s.outcomes)],
    [h[4], s.next_steps.map((x) => `- [ ] ${x.owner ? `${x.owner}: ` : ""}${x.text}${refText(x, note)}`).join("\n")],
    [h[5], s.discussion.map((x) => `- ${x.text}${refText(x, note)}`).join("\n")],
  ];
}

/**
 * P9 F3 — 79-4 AI Summary (approved 11 Nov) + #82-4 (one summary per note, part refs, out-of-date reasons) + Q1 (both
 * languages kept) + Q5 (a recording without a note gets its note in Meetings first). `note` null = a recording without
 * a note (`jobId` then names it). Never regenerates by itself.
 */
export function NoteSummary({ note, noteId, jobId, onCreated }: { note: Note | null; noteId?: string; jobId?: string; onCreated?: () => void }) {
  const [madeId, setMadeId] = useState<string | null>(null);
  // `noteId` keeps the panel mounted (and its last refusal shown) while a just-made note is still loading (Q5).
  const id = note?.id ?? noteId ?? madeId;
  const [lang, setLang] = useState<Lang>("auto");
  const [sum, setSum] = useState<Summary | null | undefined>(id ? undefined : null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  // A refusal belongs to the note + language it was asked for; switching language (or note) hides it.
  const [refused, setAct] = useState<{ err: Err; text: string; key: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [tm, setTm] = useState<TextModelState | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [emailing, setEmailing] = useState(false);
  const [pdf, setPdf] = useState<{ busy: boolean; err: string | null; key: string } | null>(null);
  const copyTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(copyTimer.current), []);
  // Only the newest request may set the summary: a late answer for another language or an older run is dropped.
  const seq = useRef(0);
  const m = useProviderMenu();
  const ro = !!note?.deleted_at;
  const ar = note?.lang === "ar";
  const rtl = ar && lang === "auto";
  const h = rtl ? HEAD.ar : HEAD.en;
  const key = `${id}:${lang}`;
  const act = refused?.key === key ? refused : null;

  const load = async () => {
    if (!id) return;
    const my = ++seq.current;
    try {
      const r = await api.noteSummary(id, lang);
      if (my !== seq.current) return;
      setSum(r);
      setLoadErr(null);
    } catch (e) {
      if (my !== seq.current) return;
      if (codeOf(e) === "no_summary") setSum(null);
      else setLoadErr(notesError(e));
    }
  };
  useEffect(() => {
    setSum(id ? undefined : null);
    void load();
  }, [id, lang]); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("notes", load, { enabled: !!id });
  // Poll 1 s while it is being written (the contract's rhythm; the `notes` topic also fires on finish).
  useEffect(() => {
    if (sum?.status !== "running") return;
    const t = setTimeout(() => void load(), 1000);
    return () => clearTimeout(t);
  }, [sum]); // eslint-disable-line react-hooks/exhaustive-deps
  // Not written yet: the hint names the model, and a Cloud one says the text leaves this machine (79-4, owner Q5).
  const empty = sum === null || (sum?.status === "failed" && !hasContent(sum));
  useEffect(() => {
    if (empty && !tm) api.textModel().then(setTm, () => {});
  }, [empty]); // eslint-disable-line react-hooks/exhaustive-deps

  const write = async () => {
    setBusy(true);
    setAct(null);
    let nid = id;
    const made = !nid;
    try {
      if (!nid) {
        // Q5: a recording without a note gets one in Meetings first (the server's default for a recording).
        try {
          nid = (await api.createNote({ job_id: jobId })).id;
        } catch (e) {
          nid = codeOf(e) === "job_has_note" ? ((e as ApiError).body as { note_id?: string }).note_id ?? null : null;
          if (!nid) throw e;
        }
      }
      const my = ++seq.current;
      const r = await api.writeNoteSummary(nid, lang);
      if (my === seq.current) setSum(r);
    } catch (e) {
      if (codeOf(e) === "running") void load();
      else setAct({ ...refusal(e), key: `${nid}:${lang}` });
    }
    // The page learns about the new note only after the write answered, so a refusal is not lost to a remount.
    if (made && nid) {
      setMadeId(nid);
      onCreated?.();
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!id) return;
    setBusy(true);
    try {
      await api.cancelNoteSummary(id, lang);
    } catch (e) {
      // 404 / 409: it finished (or was gone) before the cancel arrived — just show what is there.
      if (!(e instanceof ApiError && (e.status === 404 || e.status === 409))) setAct({ ...refusal(e), key });
    }
    await load();
    setBusy(false);
  };
  const downloadPdf = async () => {
    if (!id) return;
    setPdf({ busy: true, err: null, key });
    try {
      const { blob, filename } = await api.exportNote(id, { format: "pdf", parts: ["summary"], summary_lang: lang });
      saveBlob(blob, filename ?? `${note?.title || "AI summary"}.pdf`);
      setPdf(null);
    } catch (e) {
      setPdf({ busy: false, key, err: codeOf(e) === "pdf_failed" ? "Couldn't make the PDF — the PDF tool didn't start." : notesError(e) });
    }
  };
  const pdfErr = pdf?.key === key ? pdf.err : null;
  const copy = async (what: string, text: string) => {
    setCopied((await copyText(text)) ? what : null);
    clearTimeout(copyTimer.current);
    copyTimer.current = setTimeout(() => setCopied(null), 1500);
  };

  const langSwitch = ar && (
    <span className="nsum-lang" dir="ltr">
      <span className="nt-sub">Summary language</span>
      <span className="seg sm" role="group" aria-label="Summary language">
        <button type="button" aria-pressed={lang === "auto"} lang="ar" onClick={() => setLang("auto")}>العربية</button>
        <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>English</button>
      </span>
    </span>
  );
  // No text model with nothing written gets its own empty state below; over a summary (Regenerate) it is a strip.
  const strip = act && !(empty && act.err.code === "no_text_model") && (
    <div className="spstrip bad" role="alert">
      <Icon name="alert" />
      <span>{act.text}</span>
      {act.err.code === "cloud_off" || act.err.code === "no_text_model" ? <a className="btn sm" href={TEXT_MODEL}>Open System → Text model</a>
        : <button type="button" className="btn sm" disabled={busy} onClick={() => void write()}>Try again</button>}
    </div>
  );

  if (loadErr) return <div className="nsum"><div className="spstrip bad" role="alert"><Icon name="alert" /><span>Couldn't load the summary. {loadErr}</span><button type="button" className="btn sm" onClick={() => void load()}>Try again</button></div></div>;
  if (sum === undefined) return <SkeletonRows rows={4} label="Loading the summary…" />;

  // Trust the server: its own "can't run" answer (not a guess from the model field) or a refused write.
  const noModel = act?.err.code === "no_text_model" || (!!tm && !tm.ready && !!tm.reason && tm.source !== "cloud");
  if (empty && noModel) {
    return (
      <div className="sempty">
        <div className="ic"><Icon name="spark" /></div>
        <h3>No text model</h3>
        <p>{tm?.reason || "Summaries, questions and the follow-up email use your text model. Set one up first."}</p>
        <a className="btn primary" href={TEXT_MODEL}>Open System → Text model</a>
      </div>
    );
  }
  if (empty) {
    const failed = sum?.status === "failed" && sum.error && sum.error.code !== "cancelled" ? sum.error : null;
    return (
      <div className="nsum">
        {langSwitch && <div className="nsum-h">{langSwitch}</div>}
        {strip}
        {failed && <div className="spstrip bad" role="alert"><Icon name="alert" /><span>{failLine(failed)}</span></div>}
        <div className="sempty">
          <div className="ic"><Icon name="spark" /></div>
          <h3>No summary yet</h3>
          <p>Purpose, key subjects, decisions, next steps and the discussion — from your notes, your marks and the transcript.</p>
          {!ro && (
            <button type="button" className="btn primary" disabled={busy} onClick={() => void write()}>
              <Icon name="spark" />Write summary{lang === "en" && ar ? " in English" : ""}
            </button>
          )}
          {tm?.source === "cloud" ? (
            <p className="hint2">
              <CloudIcon className="i nsum-ci" />{" "}
              {tm.cloud_allowed ? "Cloud text model: the transcript text leaves this machine." : "Cloud text model: sending text to the cloud is off — turn it on in System → Text model."}
            </p>
          ) : tm?.model ? (
            <p className="hint2">{tm.model} · local</p>
          ) : null}
        </div>
      </div>
    );
  }
  const s = sum!;
  const meta = (
    <div className="nsum-meta" dir="ltr">
      {s.cloud ? <span className="nt-chip"><CloudIcon className="i" />cloud{s.provider ? ` · ${s.provider}` : ""}</span> : null}
      <span>{[s.model, !s.cloud && (s.engine === "builtin" ? "built-in" : "local"), fmtDate(s.created_at), inputsLine(s)].filter(Boolean).join(" · ")}</span>
    </div>
  );
  if (s.status === "running") {
    const p = s.progress;
    const total = Math.max(1, p?.total ?? 1);
    const done = Math.min(total, p?.done ?? 0);
    return (
      <div className="nsum">
        <div className="nsum-h"><div><h3><Icon name="spark" />AI summary</h3>{meta}</div>{langSwitch}</div>
        <div className="nsum-run" aria-live="polite">
          <div className="nsum-rl">
            <b>Writing summary · part {Math.min(done + 1, total)} of {total}</b>
            {p?.step && <span className="nt-sub">{p.step}…</span>}
            {!ro && <button type="button" className="btn sm" disabled={busy} onClick={() => void cancel()}>Cancel</button>}
          </div>
          <div className="pbar" role="progressbar" aria-label="Writing summary" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
            <i style={{ width: `${(done / total) * 100}%` }} />
          </div>
          <span className="nt-sub">You can leave this page.</span>
        </div>
      </div>
    );
  }
  const secs = sections(s, note, h);
  const all = (md: boolean) => secs.filter(([, t]) => t).map(([k, t]) => (md ? `## ${k}\n\n${t}` : `${k}\n${t}`)).join("\n\n");
  const failed = s.status === "failed" && s.error && s.error.code !== "cancelled" ? s.error : null;
  const d = rtl ? dirOf("ar") : {};
  // A plain function, not a component: a component made here would remount (and drop focus) on every render.
  const sec = (i: number, children: React.ReactNode) =>
    secs[i - 1][1] ? (
      <section className="nsum-sec" aria-label={h[i]}>
        <h4>{h[i]}<button type="button" className="cp" onClick={() => void copy(h[i], secs[i - 1][1])}>{copied === h[i] ? "Copied" : "Copy"}</button></h4>
        {children}
      </section>
    ) : null;
  return (
    <div className="nsum" {...d}>
      <div className="nsum-h">
        <div><h3><Icon name="spark" />{h[0]}</h3>{meta}</div>
        <span className="end" dir="ltr" ref={m.wrap}>
          {langSwitch}
          <button ref={m.toggle} type="button" className="btn sm" aria-haspopup="menu" aria-expanded={m.open} onClick={() => m.setOpen((o) => !o)}>
            {pdf?.busy ? <span className="spin" aria-hidden="true" /> : <Icon name="copy" />}{pdf?.busy ? "Making the PDF…" : copied === "all" ? "Copied" : "Copy"}<Icon name="chev" />
          </button>
          <span className="sr" aria-live="polite">{pdf?.busy ? "Making the PDF…" : ""}</span>
          {m.open && (
            <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={200}>
              <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label="Copy the summary">
                <button type="button" role="menuitem" onClick={() => { m.setOpen(false); void copy("all", all(false)); }}>Copy all</button>
                <button type="button" role="menuitem" onClick={() => { m.setOpen(false); void copy("all", all(true)); }}>Copy as Markdown</button>
                <button type="button" role="menuitem" disabled={s.status !== "done" || !!pdf?.busy} onClick={() => { m.setOpen(false); void downloadPdf(); }}>Download PDF</button>
              </div>
            </PortalMenu>
          )}
          {!ro && <button type="button" className="btn sm" disabled={busy} onClick={() => void write()}><Icon name="restart" />Regenerate</button>}
          {!ro && note && <button type="button" className="btn sm" onClick={() => setEmailing(true)}><Icon name="mail" />Follow-up email</button>}
        </span>
      </div>
      {emailing && note && <EmailDialog note={note} onClose={() => setEmailing(false)} />}
      {strip}
      {pdfErr && (
        <div className="spstrip bad" role="alert" dir="ltr">
          <Icon name="alert" /><span>{pdfErr}</span>
          <button type="button" className="btn sm" onClick={() => void downloadPdf()}>Try again</button>
        </div>
      )}
      {failed ? (
        <div className="spstrip bad" role="alert" dir="ltr">
          <Icon name="alert" /><span><b>{failLine(failed)}</b> The previous summary below is kept.</span>
          {!ro && <button type="button" className="btn sm" disabled={busy} onClick={() => void write()}>Try again</button>}
        </div>
      ) : s.stale && (
        <div className="spstrip amb" role="status" dir="ltr">
          <Icon name="alert" /><span><b>Out of date</b> — {staleLine(s, note)}.</span>
          {!ro && <button type="button" className="btn sm primary" disabled={busy} onClick={() => void write()}><Icon name="restart" />Regenerate</button>}
        </div>
      )}
      {sec(1, <p>{s.purpose}</p>)}
      {sec(2, <ul>{s.subjects.map((x, k) => <li key={k}>{x}</li>)}</ul>)}
      {sec(3, <ul>{s.outcomes.map((x, k) => <li key={k}>{x}</li>)}</ul>)}
      {sec(4,
        <ul className="steps">
          {s.next_steps.map((x, k) => <li key={k}>{x.owner && <span className="nt-chip who">{x.owner}</span>} {x.text} <TimeRef r={x} note={note} /></li>)}
        </ul>,
      )}
      {sec(5, <ul>{s.discussion.map((x, k) => <li key={k}>{x.text} <TimeRef r={x} note={note} /></li>)}</ul>)}
      <p className="nsum-foot" dir="ltr">
        <span aria-hidden="true">ⓘ</span>AI summary — check it against the transcript.
        {s.flags.map((f) => <span key={f} className="nt-chip amb">{FLAG[f] ?? f}</span>)}
      </p>
    </div>
  );
}
