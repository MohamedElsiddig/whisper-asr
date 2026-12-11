import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { useChange } from "../api/changes";
import type { Attendee, CalendarAccount, CalendarEvent, JobDetail, Meeting } from "../api/types";
import { attendeeName, attendeeNote, codeOf, coverage, dayLabel, hmRange, hueOf, initials, platformLabel, whenLine } from "../lib/meetings";
import { hrefFor } from "../lib/router";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { Icon } from "./Icons";
import { SkeletonRows, SysError } from "./SysStates";

/**
 * P5 #80-10 B (owner, 11 Nov: "do B"): a separate Meeting box under the job header — Event, When, Platform, Attendees
 * (talk time / silent / declined, + Add), Change event and Unlink. States: two events overlap → pick one (`candidates`),
 * no event → Link to an event…. Data: `GET/PUT/DELETE /api/jobs/{id}/meeting`, `POST …/meeting/attendees`,
 * `GET /api/calendar/events`; re-read on the `meetings` topic.
 */

export function Avatar({ name, self = false }: { name: string; self?: boolean }) {
  return (
    <span className={`p80-av${self ? " me" : ""}`} style={{ "--h": hueOf(name) } as React.CSSProperties} aria-hidden="true">
      {initials(name, self)}
    </span>
  );
}

function Chip({ a }: { a: Attendee }) {
  const { note, cls } = attendeeNote(a);
  return (
    <li className={`p80-chip${cls ? ` ${cls}` : ""}`}>
      <Avatar name={a.name} self={a.is_self} />
      <span className="p80-nm">{attendeeName(a)}</span>
      {note && <small>{note}</small>}
    </li>
  );
}

const MATCH: Record<string, string> = { auto: "matched automatically", client: "matched when recorded", manual: "linked by you" };

export function MeetingBox({ job }: { job: JobDetail }) {
  const uid = useId();
  const [m, setM] = useState<Meeting | null>(null);
  const [gone, setGone] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cal, setCal] = useState<CalendarAccount | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [confirmUnlink, setConfirmUnlink] = useState(false);

  const seq = useRef(0); // only the newest read lands (job id change, overlapping reads)
  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      const x = await api.meeting.get(job.id);
      if (n !== seq.current) return;
      setM(x);
      setGone(false);
      setErr(null);
    } catch (e) {
      if (n !== seq.current) return;
      if (codeOf(e) === "meeting_not_found") setGone(true);
      else setErr(e instanceof Error ? e.message : String(e));
    }
  }, [job.id]);
  useEffect(() => {
    void load();
  }, [load]);
  useChange("meetings", load);

  // "Work calendar": the linked event's account (one read, only when there is an event).
  const acc = m?.event?.account_id;
  useEffect(() => {
    if (!acc) return setCal(null);
    let live = true;
    api.calendars.list().then((r) => live && setCal(r.accounts.find((a) => a.id === acc) ?? null), () => {});
    return () => {
      live = false;
    };
  }, [acc]);

  async function write(fn: () => Promise<Meeting | void>) {
    setBusy(true);
    setErr(null);
    try {
      const r = await fn();
      if (r) setM(r);
      setGone(!r);
      setConfirmUnlink(false);
    } catch (e) {
      setErr(codeOf(e) === "calendar_unavailable" ? "Calendars aren't available right now. Try again in a minute." : e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  const link = (ev: Pick<CalendarEvent, "account_id" | "uid" | "starts_at">) =>
    write(() => api.meeting.put(job.id, { event: { account_id: ev.account_id, uid: ev.uid, starts_at: ev.starts_at } }));
  const unlink = () => write(() => api.meeting.unlink(job.id));

  const errLine = err && <p className="p80-err" role="alert">{err}</p>;
  const bareBox = (
    <div className="p80-box">
      <div className="p80-row">
        <span className="p80-plat"><Icon name="cal" />Not linked to a calendar event</span>
        <EventPicker job={job} label="Link to an event…" busy={busy} onPick={link} link />
        <span className="sub">Nothing on your calendars overlapped this recording.</span>
      </div>
      {errLine}
    </div>
  );
  // A meeting recording keeps its box after Unlink, so it can be linked again (PUT creates the meeting).
  if (gone) return job.source === "meeting" ? bareBox : null;
  if (!m) return err ? <div className="p80-box"><SysError onRetry={() => void load()}>Couldn't load the meeting. {err}</SysError></div> : <div className="p80-box"><SkeletonRows rows={2} label="Loading the meeting…" /></div>;

  const cands = m.match === "suggested" ? m.candidates ?? [] : [];
  if (cands.length) {
    const sel = pick ?? `${cands[0].account_id}/${cands[0].uid}/${cands[0].starts_at}`;
    const chosen = cands.find((c) => `${c.account_id}/${c.uid}/${c.starts_at}` === sel) ?? cands[0];
    return (
      <div className="p80-box warn" role="group" aria-labelledby={`${uid}-h`}>
        <h3 id={`${uid}-h`}><Icon name="cal" />Which meeting was this?</h3>
        <p>{cands.length === 2 ? "Two" : cands.length} events on your calendars overlap this recording. Pick one to add its title and attendees.</p>
        <div className="p80-cands" role="radiogroup" aria-label="Calendar events">
          {cands.map((c) => {
            const k = `${c.account_id}/${c.uid}/${c.starts_at}`;
            const cov = coverage(c, job);
            const plat = platformLabel(c.platform);
            return (
              <label key={k} className={`p80-cand${k === sel ? " on" : ""}`}>
                <input type="radio" name={`${uid}-ev`} checked={k === sel} onChange={() => setPick(k)} />
                <b>{c.title}</b>
                <small>
                  {hmRange(c.starts_at, c.ends_at)}
                  {plat && <> · <Icon name="vid" /> {plat}</>}
                  {" · "}{c.attendees.length} people{cov != null && ` · covers ${cov} % of the recording`}
                </small>
              </label>
            );
          })}
        </div>
        <div className="p80-row">
          <button type="button" className="btn sm primary" disabled={busy} onClick={() => void link(chosen)}>Link this event</button>
          <button type="button" className="btn sm ghost" disabled={busy} onClick={() => void unlink()}>Not a meeting</button>
          <span className="sub">You can change it later.</span>
        </div>
        {errLine}
      </div>
    );
  }

  if (!m.event && !m.title && !m.attendees.length) return bareBox;

  const when = whenLine(m, job);
  const plat = platformLabel(m.platform, true);
  const event = [m.title, m.event ? (cal ? `${cal.label} calendar` : null) : "not linked to a calendar event", m.event && m.match ? MATCH[m.match] : null].filter(Boolean).join(" · ");
  return (
    <div className="p80-box" role="group" aria-labelledby={`${uid}-h`}>
      <div className="p80-row p80-mh">
        <h3 id={`${uid}-h`}><Icon name="cal" />Meeting</h3>
        <span className="end">
          <EventPicker job={job} label={m.event ? "Change event" : "Link to an event…"} busy={busy} onPick={link} />
          <button type="button" className="btn sm ghost" disabled={busy} aria-expanded={confirmUnlink} onClick={() => setConfirmUnlink(true)}>Unlink</button>
        </span>
      </div>
      {confirmUnlink && (
        <div className="p80-row p80-confirm" role="group" aria-label="Unlink the meeting">
          <span>Unlink this meeting? Its attendees are removed; the action items stay.</span>
          <button type="button" className="btn sm danger" disabled={busy} onClick={() => void unlink()} autoFocus>Unlink</button>
          <button type="button" className="btn sm ghost" onClick={() => setConfirmUnlink(false)}>Cancel</button>
        </div>
      )}
      <dl className="p80-mkv">
        <dt>Event</dt>
        <dd>{event}</dd>
        {when && <><dt>When</dt><dd>{when}</dd></>}
        {plat && <><dt>Platform</dt><dd><Icon name="vid" />{plat}</dd></>}
        <dt>Attendees</dt>
        <dd>
          <ul className="p80-chips" aria-label="Attendees">
            {m.attendees.map((a) => <Chip key={a.id} a={a} />)}
            <li><AddAttendee jobId={job.id} declined={m.attendees.filter((a) => attendeeNote(a).cls === "off").map((a) => a.name)} onAdded={(a) => setM((x) => (x ? { ...x, attendees: [...x.attendees, a] } : x))} /></li>
          </ul>
        </dd>
        <FromRow cal={cal} organiser={m.attendees.some((a) => a.is_self && a.is_organizer)} />
      </dl>
      {errLine}
    </div>
  );
}

const IMPORT_LATER = "Importing from Teams and Meet arrives in a later update";

/**
 * P12 p12w-2: "From Teams / From Meet" on a meeting you organised, from a Microsoft/Google calendar. The actions run in
 * Whisper Dictate holding a device sign-in or on the server (P5 §7.6); a browser can't reach a
 * device-held sign-in, so it says where to go. Both import paths are S12: until then the buttons are disabled.
 * shortcut: personal Microsoft/Google accounts (calendar only) are not told apart yet; upgrade when S12 reads scopes.
 */
function FromRow({ cal, organiser }: { cal: CalendarAccount | null; organiser: boolean }) {
  const why = useId();
  if (!cal || cal.kind === "ics" || !organiser) return null;
  const elsewhere = cal.held === "device";
  return (
    <>
      <dt>{cal.kind === "microsoft" ? "From Teams" : "From Meet"}</dt>
      <dd>
        {elsewhere ? (
          <span>Open this recording in Whisper Dictate to import attendance or the transcript — the {cal.label} sign-in is kept on {cal.device}.</span>
        ) : (
          <>
            {["Attendance", "Import transcript", "Import recording…"].map((n) => (
              <button key={n} type="button" className="btn sm" disabled title={IMPORT_LATER} aria-describedby={why}>{n}</button>
            ))}
            <span className="sub">only when you ask · meetings you organise</span>
            <span className="sr" id={why}>{IMPORT_LATER}</span>
          </>
        )}
      </dd>
    </>
  );
}

/** Change event / Link to an event…: the cached calendar events (now − 1 day … now + 2 days) in a menu. */
function EventPicker({ job, label, busy, onPick, link = false }: { job: JobDetail; label: string; busy: boolean; onPick: (e: CalendarEvent) => void; link?: boolean }) {
  const mn = useProviderMenu();
  const [evs, setEvs] = useState<CalendarEvent[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!mn.open) return;
    setEvs(null);
    setErr(null);
    api.calendars.events().then((r) => setEvs([...r.items].sort((a, b) => a.starts_at.localeCompare(b.starts_at))), (e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [mn.open]);
  return (
    <span ref={mn.wrap}>
      <button ref={mn.toggle} type="button" className={link ? "p80-lnk" : "btn sm ghost"} aria-haspopup="menu" aria-expanded={mn.open} disabled={busy} onClick={() => mn.setOpen((o) => !o)}>
        {label}
      </button>
      {mn.open && (
        <PortalMenu anchor={mn.toggle} onClose={() => mn.setOpen(false)} width={360} align={link ? "start" : "end"}>
          <div className="menu pmenu" role="menu" ref={mn.menu} onKeyDown={mn.onMenuKey} aria-label="Calendar events">
            <div className="mh micro">Calendar events</div>
            {err ? <p className="p80-err" role="alert">{err}</p>
            : !evs ? <p className="sub p80-mp">Loading events…</p>
            : !evs.length ? (
              <a role="menuitem" href={hrefFor.systemSection("calendars")} onClick={() => mn.setOpen(false)}>No events from yesterday to the day after tomorrow · Calendars…</a>
            ) : evs.map((e) => (
              <button key={`${e.account_id}/${e.uid}/${e.starts_at}`} type="button" role="menuitem" className="p80-evi" onClick={() => { mn.setOpen(false); onPick(e); }}>
                <b>{e.title}</b>
                <span className="sub">{dayLabel(e.starts_at)} {hmRange(e.starts_at, e.ends_at)}{coverage(e, job) ? " · overlaps" : ""}</span>
              </button>
            ))}
          </div>
        </PortalMenu>
      )}
    </span>
  );
}

/** + Add: someone who was there but is not on the invite (`source: manual`). */
export function AddAttendee({ jobId, declined, onAdded, label = "+ Add", initial = "" }: { jobId: string; declined: string[]; onAdded: (a: Attendee) => void; label?: string; initial?: string }) {
  const uid = useId();
  const mn = useProviderMenu();
  const [name, setName] = useState(initial);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const close = () => {
    mn.setOpen(false);
    mn.toggle.current?.focus();
  };
  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      onAdded(await api.meeting.addAttendee(jobId, { name: name.trim(), ...(email.trim() ? { email: email.trim() } : {}) }));
      setName("");
      setEmail("");
      close();
    } catch (x) {
      setErr(x instanceof Error ? x.message : String(x));
    } finally {
      setBusy(false);
    }
  }
  return (
    <span ref={mn.wrap}>
      <button ref={mn.toggle} type="button" className="p80-chip add" aria-haspopup="dialog" aria-expanded={mn.open} onClick={() => { setName(initial); mn.setOpen((o) => !o); }}>
        {label}
      </button>
      {mn.open && (
        <PortalMenu anchor={mn.toggle} onClose={() => mn.setOpen(false)} width={320} align="start">
          <div className="menu pmenu p80-pop" role="dialog" aria-labelledby={`${uid}-h`} ref={mn.menu} onKeyDown={(e) => e.key === "Escape" && close()}>
           <form onSubmit={(e) => void add(e)}>
            <div className="mh micro" id={`${uid}-h`}>Add someone who was there</div>
            <input className="p80-in" aria-label="Name" placeholder="Name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} autoFocus />
            <input className="p80-in" type="email" aria-label="Email (optional, kept on this machine)" placeholder="Email (optional, kept on this machine)" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} />
            {declined.length > 0 && <><hr /><p className="sub p80-mp">From the calendar · {declined.join(", ")} declined</p></>}
            {err && <p className="p80-err" role="alert">{err}</p>}
            <div className="p80-row p80-popb">
              <button type="button" className="btn sm ghost" onClick={close}>Cancel</button>
              <button type="submit" className="btn sm primary" disabled={busy || !name.trim()}>Add</button>
            </div>
           </form>
          </div>
        </PortalMenu>
      )}
    </span>
  );
}
