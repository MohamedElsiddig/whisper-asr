import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { useChange } from "../api/changes";
import type { ActionItem, Attendee, JobDetail } from "../api/types";
import { fmtChip } from "../lib/format";
import { attendeeNote, codeOf, dueLabel, hasMeetingNotes, saidName } from "../lib/meetings";
import { hrefFor } from "../lib/router";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { Icon } from "./Icons";
import { Avatar } from "./Meeting";
import { SkeletonRows, SysError } from "./SysStates";

/**
 * P5 #80-13 A (owner, 11 Nov): the Action items tab — a checklist (checkbox, text, assignee pill, due chip / + Due date,
 * ▶ time ref, ⋯ Edit / Delete), Get from Meeting notes + Add item, `▸ N done` collapsed, empty with / without Meeting
 * notes. Data: `GET/POST /api/jobs/{id}/action-items`, `PATCH/DELETE /api/action-items/{id}`, `POST …/extract`; the
 * assignees are the meeting's attendees (`GET …/meeting`). Re-read on the `meetings` topic.
 */

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function ActionItemsPanel({ job }: { job: JobDetail }) {
  const uid = useId();
  const [items, setItems] = useState<ActionItem[] | null>(null);
  const [people, setPeople] = useState<Attendee[]>([]);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [noDoc, setNoDoc] = useState(false);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [showDone, setShowDone] = useState(false);

  const seq = useRef(0); // only the newest read lands (job id change, overlapping reads)
  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      const [r, m] = await Promise.all([api.actionItems.list(job.id), api.meeting.get(job.id).catch((e) => (codeOf(e) === "meeting_not_found" ? null : Promise.reject(e)))]);
      if (n !== seq.current) return;
      setItems(r.items);
      setPeople(m?.attendees ?? []);
      setLoadErr(null);
    } catch (e) {
      if (n === seq.current) setLoadErr(msg(e));
    }
  }, [job.id]);
  useEffect(() => {
    void load();
  }, [load]);
  useChange("meetings", load, { skipOwn: true });

  const put = (it: ActionItem) => setItems((xs) => (xs ? (xs.some((x) => x.id === it.id) ? xs.map((x) => (x.id === it.id ? it : x)) : [...xs, it]) : xs));
  async function run<T>(fn: () => Promise<T>, then: (v: T) => void) {
    setErr(null);
    setNote(null);
    try {
      then(await fn());
      return true;
    } catch (e) {
      setErr(msg(e));
      return false;
    }
  }
  const patch = (id: string, b: Parameters<typeof api.actionItems.patch>[1]) => run(() => api.actionItems.patch(id, b), put);
  const remove = (id: string) => run(() => api.actionItems.remove(id), () => setItems((xs) => xs?.filter((x) => x.id !== id) ?? xs));
  async function extract() {
    setBusy(true);
    setErr(null);
    setNote(null);
    try {
      const r = await api.actionItems.extract(job.id);
      setItems(r.items);
      if (!r.added) setNote(r.kept ? `Nothing new in Meeting notes (${r.kept} already here).` : "Meeting notes have no action items.");
    } catch (e) {
      if (codeOf(e) === "no_document") setNoDoc(true);
      else setErr(msg(e));
    } finally {
      setBusy(false);
    }
  }

  if (!items) return loadErr ? <SysError onRetry={() => void load()}>Couldn't load the action items. {loadErr}</SysError> : <SkeletonRows rows={3} label="Loading action items…" />;

  const notes = hasMeetingNotes(job) && !noDoc;
  const open = items.filter((x) => x.status === "open").sort((a, b) => a.position - b.position);
  const done = items.filter((x) => x.status === "done");
  const addForm = adding && <AddForm onCancel={() => setAdding(false)} onAdd={(text) => run(() => api.actionItems.add(job.id, { text }), (it) => { put(it); setAdding(false); })} />;
  const lines = (
    <>
      {err && <p className="p80-err" role="alert">{err}</p>}
      {note && <p className="sub p80-note" role="status">{note}</p>}
    </>
  );

  if (!items.length)
    return (
      <div className="p80-ai">
        {addForm || (
          <div className="p80-empty">
            <div className="p80-ebox" aria-hidden="true" />
            <h3>No action items yet</h3>
            {notes ? (
              <>
                <p>Meeting notes for this recording list who does what.</p>
                <div className="btns">
                  <button type="button" className="btn sm primary" disabled={busy} onClick={() => void extract()}>Get them from Meeting notes</button>
                  <button type="button" className="btn sm" onClick={() => setAdding(true)}>Add item</button>
                </div>
              </>
            ) : (
              <>
                <p>Generate Meeting notes first — they pick out who does what — or add one yourself.</p>
                <div className="btns">
                  <a className="btn sm primary" href={hrefFor.jobTab(job.id, "transcript")}>Generate Meeting notes</a>
                  <button type="button" className="btn sm" onClick={() => setAdding(true)}>Add item</button>
                </div>
              </>
            )}
          </div>
        )}
        {lines}
      </div>
    );

  const fromDoc = open.some((x) => x.origin === "document");
  return (
    <div className="p80-ai">
      <div className="p80-aih">
        <h3 id={`${uid}-h`}>Action items</h3>
        <span className="sub">{open.length} open{fromDoc ? " · from Meeting notes, matched to the attendees" : ""}</span>
        <span className="end">
          <button type="button" className="btn sm" disabled={busy || noDoc} title={noDoc ? "This recording has no Meeting notes yet" : undefined} onClick={() => void extract()}>Get from Meeting notes</button>
          <button type="button" className="btn sm primary" disabled={adding} onClick={() => setAdding(true)}>Add item</button>
        </span>
      </div>
      {noDoc && <p className="sub p80-note" role="status">This recording has no Meeting notes yet — generate them on the Transcript tab.</p>}
      {lines}
      {addForm}
      <ul className="p80-list" aria-labelledby={`${uid}-h`}>
        {open.map((it) => <Row key={it.id} it={it} job={job} people={people} onPatch={patch} onRemove={remove} onPerson={(a) => setPeople((p) => [...p, a])} onError={setErr} />)}
      </ul>
      {done.length > 0 && (
        <>
          <button type="button" className="p80-donex" aria-expanded={showDone} onClick={() => setShowDone((s) => !s)}>
            {showDone ? "▾" : "▸"} {done.length} done
          </button>
          {showDone && (
            <ul className="p80-list" aria-label="Done">
              {done.map((it) => <Row key={it.id} it={it} job={job} people={people} onPatch={patch} onRemove={remove} onPerson={(a) => setPeople((p) => [...p, a])} onError={setErr} />)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function AddForm({ onAdd, onCancel, initial = "", label = "Add" }: { onAdd: (t: string) => void; onCancel: () => void; initial?: string; label?: string }) {
  const [t, setT] = useState(initial);
  return (
    <form className="p80-row p80-addf" onSubmit={(e) => { e.preventDefault(); if (t.trim()) onAdd(t.trim()); }} onKeyDown={(e) => e.key === "Escape" && onCancel()}>
      <input className="p80-in" aria-label="Action item" placeholder="What needs doing?" value={t} maxLength={500} onChange={(e) => setT(e.target.value)} autoFocus />
      <button type="submit" className="btn sm primary" disabled={!t.trim()}>{label}</button>
      <button type="button" className="btn sm ghost" onClick={onCancel}>Cancel</button>
    </form>
  );
}

type RowProps = {
  it: ActionItem;
  job: JobDetail;
  people: Attendee[];
  onPatch: (id: string, b: Parameters<typeof api.actionItems.patch>[1]) => Promise<boolean>;
  onRemove: (id: string) => Promise<boolean>;
  onPerson: (a: Attendee) => void;
  onError: (t: string) => void;
};

function Row({ it, job, people, onPatch, onRemove, onPerson, onError }: RowProps) {
  const [editing, setEditing] = useState(false);
  const [dueOpen, setDueOpen] = useState(false);
  const menu = useProviderMenu();
  const { text, said } = saidName(it.text, !!it.assignee_id);
  const done = it.status === "done";
  return (
    <li className={`p80-it${done ? " done" : ""}`}>
      <input type="checkbox" className="p80-cb" checked={done} aria-label={`Done: ${text}`} onChange={() => void onPatch(it.id, { status: done ? "open" : "done" })} />
      {editing ? (
        <AddForm label="Save" initial={it.text} onCancel={() => setEditing(false)} onAdd={(t) => void onPatch(it.id, { text: t }).then((ok) => ok && setEditing(false))} />
      ) : (
        <span className="tx">{text}</span>
      )}
      <span className="mt">
        <Assignee it={it} said={said} text={text} job={job} people={people} onPatch={onPatch} onPerson={onPerson} onError={onError} />
        {dueOpen ? (
          <input
            type="date"
            className="p80-in p80-date"
            aria-label={`Due date: ${text}`}
            defaultValue={it.due && /^\d{4}-\d{2}-\d{2}$/.test(it.due) ? it.due : ""}
            autoFocus
            onChange={(e) => void onPatch(it.id, { due: e.target.value || null })}
            onBlur={() => setDueOpen(false)}
            onKeyDown={(e) => (e.key === "Escape" || e.key === "Enter") && setDueOpen(false)}
          />
        ) : (
          <button type="button" className={`p80-due${it.due ? "" : " add"}`} aria-label={it.due ? `Due ${dueLabel(it.due)}, change` : `Add a due date: ${text}`} onClick={() => setDueOpen(true)}>
            {it.due ? <><Icon name="cal" />{dueLabel(it.due)}</> : "+ Due date"}
          </button>
        )}
        {it.t_sec != null && (
          <a className="p80-tref" href={hrefFor.jobTab(job.id, "transcript", it.t_sec)} aria-label={`Play from ${fmtChip(it.t_sec)}`}>
            <Icon name="play" />{fmtChip(it.t_sec)}
          </a>
        )}
      </span>
      <span className="act" ref={menu.wrap}>
        <button ref={menu.toggle} type="button" className="iconbtn" aria-label={`More actions: ${text}`} aria-haspopup="menu" aria-expanded={menu.open} onClick={() => menu.setOpen((o) => !o)}>
          <Icon name="more" />
        </button>
        {menu.open && (
          <PortalMenu anchor={menu.toggle} onClose={() => menu.setOpen(false)} width={160}>
            <div className="menu pmenu" role="menu" ref={menu.menu} onKeyDown={menu.onMenuKey} aria-label="Action item">
              <button type="button" role="menuitem" onClick={() => { menu.setOpen(false); setEditing(true); }}>Edit</button>
              <button type="button" role="menuitem" className="danger" onClick={() => { menu.setOpen(false); void onRemove(it.id); }}>Delete</button>
            </div>
          </PortalMenu>
        )}
      </span>
    </li>
  );
}

/** The assignee pill + picker: Me, the attendees, Unassigned (· said “Morgan”), + Add Morgan as an attendee…. */
function Assignee({ it, said, text, job, people, onPatch, onPerson, onError }: { it: ActionItem; said: string | null; text: string } & Pick<RowProps, "job" | "people" | "onPatch" | "onPerson" | "onError">) {
  const mn = useProviderMenu();
  const who = people.find((p) => p.id === it.assignee_id);
  const me = people.filter((p) => p.is_self);
  const others = people.filter((p) => !p.is_self);
  const pickTo = (id: string | null) => {
    mn.setOpen(false);
    void onPatch(it.id, { assignee_id: id });
  };
  async function addSaid() {
    if (!said) return;
    mn.setOpen(false);
    try {
      const a = await api.meeting.addAttendee(job.id, { name: said });
      onPerson(a);
      await onPatch(it.id, { assignee_id: a.id, text });
    } catch (e) {
      onError(msg(e));
    }
  }
  const opt = (p: Attendee) => (
    <button key={p.id} type="button" role="menuitem" aria-current={p.id === it.assignee_id ? "true" : undefined} onClick={() => pickTo(p.id)}>
      <Avatar name={p.name} self={p.is_self} />
      {p.is_self ? "Me" : p.name}
      <span className="sub">{p.is_self ? "" : attendeeNote(p).cls === "off" ? "declined" : attendeeNote(p).cls === "silent" ? "silent" : "attendee"}</span>
    </button>
  );
  const name = it.assignee_id ? (who?.is_self ? "Me" : who?.name ?? it.assignee_name ?? "Assigned") : null;
  return (
    <span ref={mn.wrap}>
      <button ref={mn.toggle} type="button" className={`p80-who${name ? "" : " un"}`} aria-haspopup="menu" aria-expanded={mn.open} aria-label={`Assigned to ${name ?? "nobody"}${said ? `, said ${said}` : ""}: change`} onClick={() => mn.setOpen((o) => !o)}>
        {name ? <><Avatar name={who?.name ?? name} self={!!who?.is_self} />{name}</> : <>Unassigned{said && <> · <span className="p80-said">said “{said}”</span></>}</>}
      </button>
      {mn.open && (
        <PortalMenu anchor={mn.toggle} onClose={() => mn.setOpen(false)} width={260} align="start">
          <div className="menu pmenu" role="menu" ref={mn.menu} onKeyDown={mn.onMenuKey} aria-label="Assign to">
            <div className="mh micro">Assign to</div>
            {me.map(opt)}
            {others.map(opt)}
            {people.length > 0 && <hr />}
            <button type="button" role="menuitem" aria-current={!it.assignee_id ? "true" : undefined} onClick={() => pickTo(null)}>
              <span className="p80-who un">Unassigned</span>
              {said && <span className="sub">said “{said}”</span>}
            </button>
            {said && (
              <button type="button" role="menuitem" className="p80-addo" onClick={() => void addSaid()}>+ Add {said} as an attendee…</button>
            )}
          </div>
        </PortalMenu>
      )}
    </span>
  );
}
