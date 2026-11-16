import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { api, urls, withClientId } from "../api/client";
import { loadDetail, upsertJob, useStore } from "../api/store";
import type { JobDetail, JobSpeaker, Person, Segment } from "../api/types";
import { fmtChip, fmtClock, plural, relTime } from "../lib/format";
import { hrefFor, navigate } from "../lib/router";
import { isMe, slotClass, speakerStatus, speakersError } from "../lib/speakers";
import { PortalMenu } from "./ExportBar";
import { Icon } from "./Icons";

/**
 * #78 (approved 11 Nov) — P4 Speakers in the console: 78-2 Name a speaker (popover, phone sheet), 78-3 the
 * consent dialog, 78-4 a line's speaker menu, 78-5 the Speakers tab, 78-6 the status strip, A87 the suggested name.
 * Every write reloads the job detail (names on every line at once); `people` change events refresh the list.
 */

const narrow = () => typeof window !== "undefined" && !!window.matchMedia?.("(max-width: 700px)").matches;

/** A speaker's name chip (a button when it does something). */
export function NameChip({ sp, name, onClick, label }: { sp: Pick<JobSpeaker, "key" | "person" | "ordinal">; name: string; onClick?: (el: HTMLElement) => void; label?: string }) {
  const cls = `spk ${slotClass(sp)}`;
  if (!onClick) return <span className={cls}>{name}</span>;
  return (
    <button type="button" className={cls} aria-label={label ?? `Speaker: ${name} — rename`} title={name} onClick={(e) => onClick(e.currentTarget)}>
      {name}
    </button>
  );
}

/** A87: a name heard in a self-introduction, only suggested — Use renames, Dismiss stops it coming back. */
export function SuggestionChip({ sp, onAnswer }: { sp: JobSpeaker; onAnswer: (key: string, a: "accept" | "dismiss") => void }) {
  if (!sp.suggestion) return null;
  return (
    <span className="spsug" title={`Heard: “${sp.suggestion.quote}”`}>
      <span dir="auto">
        <span className="sr">Suggested name: </span>
        {sp.suggestion.name}?
      </span>
      <button type="button" className="lnk" onClick={() => onAnswer(sp.key, "accept")} aria-label={`Use the name ${sp.suggestion.name} for ${sp.name}`}>Use</button>
      <button type="button" className="lnk mute" onClick={() => onAnswer(sp.key, "dismiss")} aria-label={`Dismiss the suggested name ${sp.suggestion.name}`}>Dismiss</button>
    </span>
  );
}

/** Why a speaker's voice can't be remembered (`can_enrol` false), from the server's `enrol_block`. */
export const enrolBlock = (sp: JobSpeaker): string | null =>
  sp.can_enrol ? null
  : sp.enrol_block === "short" ? `Only ${Math.round(sp.talk_sec)} s of this voice here — at least 20 s are needed.`
  : sp.enrol_block === "audio_gone" ? "No voice fingerprint for this speaker, and the audio was deleted."
  : "No voice fingerprint for this speaker (it was forgotten, or never measured). Find speakers again to measure it.";

type Open =
  | { kind: "name"; key: string; merge?: boolean; me?: boolean }
  | { kind: "line"; seg: Segment }
  | { kind: "consent"; key: string; person: Person }
  | null;

/**
 * The speaker controls of one recording: open the rename popover, a line's menu, the consent dialog; answer a
 * suggestion. `ui` renders whichever is open; `note` is the last result or refusal (shown by the caller).
 */
export function useSpeakerUi(job: JobDetail) {
  const list = useMemo(() => job.speakers_list ?? [], [job.speakers_list]);
  const byKey = useMemo(() => Object.fromEntries(list.map((s) => [s.key, s])), [list]);
  const [open, setOpen] = useState<Open>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const anchor = useRef<HTMLElement | null>(null);
  const reload = () => loadDetail(job.id);
  const close = () => {
    setOpen(null);
    if (anchor.current?.isConnected) anchor.current.focus({ preventScroll: true });
  };
  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setNote(null);
    try {
      await fn();
      if (ok) setNote({ ok: true, text: ok });
      await reload();
      return true;
    } catch (e) {
      setNote({ ok: false, text: speakersError(e) });
      return false;
    }
  };
  const openName = (key: string, el: HTMLElement, merge = false, me = false) => {
    anchor.current = el;
    setOpen({ kind: "name", key, merge, me });
  };
  const openLine = (seg: Segment, el: HTMLElement) => {
    anchor.current = el;
    setOpen({ kind: "line", seg });
  };
  const suggest = (key: string, a: "accept" | "dismiss") => void act(() => api.speakers.suggestion(job.id, key, a));
  const remember = (key: string, person: Person) => setOpen({ kind: "consent", key, person });
  /** "Remember voice" from the Speakers tab: a speaker linked to a person goes straight to consent, else name first. */
  const rememberFor = async (sp: JobSpeaker, el: HTMLElement) => {
    if (!sp.person) return openName(sp.key, el);
    try {
      const p = (await api.people.list()).find((x) => x.id === sp.person!.id);
      if (p) remember(sp.key, p);
    } catch (e) {
      setNote({ ok: false, text: speakersError(e) });
    }
  };

  const sp = open && open.kind !== "line" ? byKey[open.key] : undefined;
  const ui =
    open?.kind === "name" && sp ? (
      <NamePopover job={job} sp={sp} list={list} anchor={anchor} startMerge={!!open.merge} startMe={!!open.me} onClose={close}
        onSaved={(person, rememberIt) => {
          void reload();
          if (rememberIt && person) remember(sp.key, person);
          else close();
        }}
        onError={(t) => setNote({ ok: false, text: t })} />
    ) : open?.kind === "line" ? (
      <LineMenu seg={open.seg} list={list} anchor={anchor} onClose={close}
        onPick={(key) => {
          close();
          void act(() => api.speakers.line(job.id, open.seg.idx, key));
        }}
        onRename={(key) => setOpen({ kind: "name", key })} />
    ) : open?.kind === "consent" && sp ? (
      <ConsentDialog sp={sp} person={open.person} onClose={close}
        onDone={async () => {
          const p = open.person;
          const ok = await act(async () => {
            if (!p.is_me && !p.consent_at) await api.people.patch(p.id, { consent: true });
            await api.people.enrol(p.id, job.id, sp.key);
            await api.people.patch(p.id, { recognise: true });
          }, `${p.is_me ? "Your" : `${p.name}'s`} voice remembered.`);
          if (ok) setOpen(null);
          return ok;
        }} />
    ) : null;
  return { list, byKey, openName, openLine, suggest, rememberFor, act, ui, note, setNote };
}
export type SpeakerUi = ReturnType<typeof useSpeakerUi>;

/** The popover under its anchor on a desktop, a bottom sheet with a scrim on a phone (78-2). */
function Pop({ anchor, onClose, label, children, width = 360 }: { anchor: React.RefObject<HTMLElement | null>; onClose: () => void; label: string; children: ReactNode; width?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [sheet] = useState(narrow);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") return (e.preventDefault(), onClose());
      if (e.key !== "Tab" || !box.current) return;
      // Tab stays inside the popover while it is open (review 7).
      const items = [...box.current.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled)")];
      const first = items[0], last = items[items.length - 1];
      if (!box.current.contains(document.activeElement)) (e.preventDefault(), first?.focus());
      else if (e.shiftKey && document.activeElement === first) (e.preventDefault(), last?.focus());
      else if (!e.shiftKey && document.activeElement === last) (e.preventDefault(), first?.focus());
    };
    const onDoc = (e: MouseEvent) => !box.current?.contains(e.target as Node) && !anchor.current?.contains(e.target as Node) && onClose();
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDoc);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDoc);
    };
  }, [onClose, anchor]);
  const body = (
    <div className={`spop${sheet ? " sheet" : ""}`} role="dialog" aria-label={label} ref={box}>
      {children}
    </div>
  );
  if (sheet)
    return createPortal(
      <>
        <div className="li-back" aria-hidden="true" />
        {body}
      </>,
      document.body,
    );
  return (
    <PortalMenu anchor={anchor} onClose={onClose} width={width} align="start">
      {body}
    </PortalMenu>
  );
}

/** 78-2: Name a speaker — Name (a typed new name makes a person, 78-2 answer 3), people, This is me, Remember, Merge. */
function NamePopover({ job, sp, list, anchor, startMerge, startMe, onClose, onSaved, onError }: {
  job: JobDetail; sp: JobSpeaker; list: JobSpeaker[]; anchor: React.RefObject<HTMLElement | null>; startMerge: boolean; startMe: boolean;
  onClose: () => void; onSaved: (person: Person | null, remember: boolean) => void; onError: (t: string) => void;
}) {
  const [people, setPeople] = useState<Person[]>([]);
  const [name, setName] = useState(sp.person?.name ?? sp.label ?? "");
  const [pick, setPick] = useState<string | null>(sp.person?.id ?? null);
  const [me, setMe] = useState(!!sp.person?.is_me || startMe);
  const [rem, setRem] = useState(false);
  const [merge, setMerge] = useState(startMerge);
  const [into, setInto] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    void api.people.list().then(setPeople, () => setPeople([]));
  }, []);
  const typed = name.trim();
  const exact = people.find((p) => p.name.toLowerCase() === typed.toLowerCase());
  const shown = people.filter((p) => !typed || p.name.toLowerCase().includes(typed.toLowerCase())).slice(0, 6);
  const others = list.filter((x) => x.key !== sp.key);

  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      if (merge) {
        if (into) await api.speakers.merge(job.id, [sp.key], into);
        onSaved(null, false);
        return;
      }
      const meP = people.find((p) => p.is_me);
      const chosen = pick ?? (exact ? exact.id : null);
      let res: JobSpeaker | null = null;
      if (chosen && chosen !== sp.person?.id) res = await api.speakers.patch(job.id, sp.key, { person_id: chosen });
      else if (!chosen && typed && typed !== sp.name) res = await api.speakers.patch(job.id, sp.key, { person_name: typed });
      else if (!chosen && !typed && me) res = await api.speakers.patch(job.id, sp.key, meP ? { person_id: meP.id } : { person_name: "You" });
      const pid = res?.person?.id ?? sp.person?.id ?? null;
      if (me && pid && !(res?.person ?? sp.person)?.is_me) await api.people.patch(pid, { is_me: true });
      const person = pid ? ((await api.people.list()).find((p) => p.id === pid) ?? null) : null;
      onSaved(person, rem && !!person);
    } catch (e) {
      setErr(speakersError(e));
      onError(speakersError(e));
      setBusy(false);
    }
  };
  const enrolWhy = enrolBlock(sp) ?? (!typed && !pick && !me ? "Give a name first." : null);

  return (
    <Pop anchor={anchor} onClose={onClose} label={`Name ${sp.name}`}>
      <div className="sph">
        <NameChip sp={sp} name={sp.name} />
        <span className="sub">{plural(sp.segments, "line")} · {fmtClock(sp.talk_sec)} talk</span>
        <button type="button" className="iconbtn" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
      </div>
      <form className="spb" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        {merge ? (
          <fieldset className="spmerge">
            <legend className="splab">Merge {sp.name} into</legend>
            {others.length ? others.map((o) => (
              <label key={o.key} className="spck">
                <input type="radio" name="into" checked={into === o.key} onChange={() => setInto(o.key)} disabled={o.key === sp.key} />
                <span><NameChip sp={o} name={o.name} /></span>
              </label>
            )) : <span className="spnote">No other speaker in this recording.</span>}
            <span className="spnote">All {plural(sp.segments, "line")} of {sp.name} move to that speaker.</span>
          </fieldset>
        ) : (
          <>
            <label className="splab" htmlFor="sp-name">Name</label>
            <input id="sp-name" autoFocus className="spname" value={name} maxLength={80} autoComplete="off"
              onChange={(e) => { setName(e.target.value); setPick(null); }} />
            <div className="spsug-list" role="group" aria-label="People">
              {typed && !exact && (
                <button type="button" aria-pressed={pick == null} className={`o${pick == null ? " act" : ""}`} onClick={() => setPick(null)}>
                  + New person “{typed}”
                </button>
              )}
              {shown.length > 0 && <div className="gh">or pick someone</div>}
              {shown.map((p) => (
                <button key={p.id} type="button" aria-pressed={pick === p.id} className={`o${pick === p.id ? " act" : ""}`}
                  onClick={() => { setPick(p.id); setName(p.name); }}>
                  <span className={`spav ${p.is_me ? "sp-you" : "sp-oth"}`} aria-hidden="true">{[...p.name][0]}</span>
                  {p.name}
                  <small>{p.voiceprints.length ? "voice remembered" : "no voice yet"}</small>
                </button>
              ))}
            </div>
            <label className="spck"><input type="checkbox" checked={me} onChange={(e) => setMe(e.target.checked)} /><span><b>This is me</b></span></label>
            <label className="spck">
              <input type="checkbox" checked={rem} disabled={!!enrolWhy} onChange={(e) => setRem(e.target.checked)} aria-describedby="sp-remw" />
              <span><b>Remember this voice</b></span>
              <small id="sp-remw">{enrolWhy ?? `Name ${typed || sp.name} automatically in new recordings. Stays on this computer.`}</small>
            </label>
            <span className="spnote">Renames all {plural(sp.segments, "line")} of {sp.name} in this recording.</span>
          </>
        )}
        {err && <span className="spnote bad" role="alert">{err}</span>}
        <div className="spf">
          {!merge && sp.key !== "you" && others.length > 0 && <button type="button" className="lnk" onClick={() => setMerge(true)}>Merge with…</button>}
          <button type="button" className="btn sm push" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn sm primary" disabled={busy || (merge && !into)}>{merge ? "Merge" : "Save"}</button>
        </div>
      </form>
    </Pop>
  );
}

/** 78-4: "This line · 01:24" — move one line to another speaker, a new one, or rename its speaker. */
function LineMenu({ seg, list, anchor, onClose, onPick, onRename }: { seg: Segment; list: JobSpeaker[]; anchor: React.RefObject<HTMLElement | null>; onClose: () => void; onPick: (key: string) => void; onRename: (key: string) => void }) {
  const menu = useRef<HTMLDivElement>(null);
  const cur = seg.speaker_key ? list.find((s) => s.key === seg.speaker_key) : undefined;
  useEffect(() => {
    // The portal mounts its content a frame later and focuses its first plain menuitem; the line's own speaker wins.
    const t = setTimeout(() => (menu.current?.querySelector<HTMLElement>('[aria-checked="true"]') ?? menu.current?.querySelector<HTMLElement>("[role^=menuitem]"))?.focus({ preventScroll: true }), 50);
    // a press on the ▾ itself toggles the menu shut through its own click
    const onDoc = (e: MouseEvent) => !menu.current?.contains(e.target as Node) && !anchor.current?.contains(e.target as Node) && onClose();
    document.addEventListener("mousedown", onDoc);
    return () => {
      clearTimeout(t);
      document.removeEventListener("mousedown", onDoc);
    };
  }, [onClose, anchor]);
  const onKey = (e: React.KeyboardEvent) => {
    const items = [...(menu.current?.querySelectorAll<HTMLElement>("[role^=menuitem]") ?? [])];
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape" || e.key === "Tab") onClose();
    else if (e.key === "ArrowDown") items[(i + 1) % items.length]?.focus();
    else if (e.key === "ArrowUp") items[(i - 1 + items.length) % items.length]?.focus();
    else return;
    e.preventDefault();
  };
  // A call's line can only move within its own side (the backend keeps a line in its channel).
  const lane = cur?.lane ?? (seg.speaker === "you" ? "you" : seg.speaker === "others" ? "others" : "mono");
  const choices = list.filter((s) => lane === "mono" || s.lane === lane || (lane === "you" && s.key === "you"));
  return (
    <PortalMenu anchor={anchor} onClose={onClose} width={260} align="start">
      <div className="menu pmenu splm" role="menu" aria-label={`Speaker for the line at ${fmtChip(seg.start)}`} ref={menu} onKeyDown={onKey}>
        <div className="mh micro">This line · {fmtChip(seg.start)}</div>
        {choices.map((s) => (
          <button key={s.key} type="button" role="menuitemradio" aria-checked={s.key === seg.speaker_key} onClick={() => onPick(s.key)}>
            <span className="ck" aria-hidden="true">{s.key === seg.speaker_key ? "✓" : ""}</span>
            <NameChip sp={s} name={s.name} />
          </button>
        ))}
        <button type="button" role="menuitem" onClick={() => onPick("new")}><span className="ck" aria-hidden="true" />New speaker</button>
        {cur && (
          <>
            <hr />
            <button type="button" role="menuitem" onClick={() => onRename(cur.key)}>
              <span className="ck" aria-hidden="true" />Rename {cur.name}…<span className="sub">all {plural(cur.segments, "line")}</span>
            </button>
          </>
        )}
      </div>
    </PortalMenu>
  );
}

/** A modal's keys: focus its first control, Esc closes, Tab stays inside. */
export function useDialogKeys(dlg: React.RefObject<HTMLDivElement | null>, onClose: () => void) {
  const close = useRef(onClose);
  close.current = onClose;
  // once per open: a parent re-render (the recorder ticks) must not move the focus back
  useEffect(() => {
    dlg.current?.querySelector<HTMLElement>("input, .btn.primary, .lf .btn")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") return (e.preventDefault(), close.current());
      if (e.key !== "Tab") return;
      const items = [...(dlg.current?.querySelectorAll<HTMLElement>("button:not(:disabled), input:not([hidden]):not(:disabled), select:not(:disabled), a[href]") ?? [])];
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) (e.preventDefault(), last?.focus());
      else if (!e.shiftKey && document.activeElement === last) (e.preventDefault(), first?.focus());
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dlg]);
}

let playing: HTMLAudioElement | null = null; // one voice clip at a time

/** S4: Play a voice clip (<= 8 s); hidden once the server has no audio for it (404 `audio_gone` / `no_source`). */
export function ClipPlay({ url, label, disabled, title }: { url: string; label: string; disabled?: boolean; title?: string }) {
  const [gone, setGone] = useState(false);
  const [failed, setFailed] = useState(false);
  const loading = useRef(false);
  const mine = useRef<HTMLAudioElement | null>(null);
  useEffect(() => () => mine.current?.pause(), []);
  if (gone) return null;
  const play = async () => {
    if (loading.current) return;
    loading.current = true;
    playing?.pause();
    setFailed(false);
    let src = "";
    try {
      const r = await fetch(url, withClientId());
      if (r.status === 404) return setGone(true);
      if (!r.ok) throw new Error(String(r.status));
      src = URL.createObjectURL(await r.blob());
      const a = (playing = mine.current = new Audio(src));
      a.onended = a.onpause = () => URL.revokeObjectURL(src);
      await a.play();
    } catch {
      if (src) URL.revokeObjectURL(src);
      setFailed(true);
    } finally {
      loading.current = false;
    }
  };
  return (
    <>
      <button type="button" className="btn sm" disabled={disabled} title={title} aria-label={label} onClick={() => void play()}>
        <Icon name="play" />Play
      </button>
      {failed && <span className="spnote bad" role="alert">Couldn't play</span>}
    </>
  );
}

/** 78-5 / 78-11 footer link: how voices are recognised. */
export function HowItWorks() {
  return (
    <details className="cl-how sphow">
      <summary>How this works</summary>
      <p>
        When speakers are found in a recording, each voice is compared with the voices you remembered for people whose
        Recordings switch is on. A close match names the speaker and shows how close it was (“86% match”); anyone else stays
        “Speaker N” for you to name. A voiceprint is numbers made from how someone sounds, not the recording; a voice sample
        recorded here is deleted as soon as its voiceprint is made. Find in past recordings only suggests: nothing is renamed
        until you click “This is …”. Everything stays on this computer, and Forget all voices deletes it all.
      </p>
    </details>
  );
}

/** 78-3: Remember this voice — what a voiceprint is, the required "agreed" tick (not for "This is me"). */
function ConsentDialog({ sp, person, onClose, onDone }: { sp: JobSpeaker; person: Person; onClose: () => void; onDone: () => Promise<boolean> }) {
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const dlg = useRef<HTMLDivElement>(null);
  const me = person.is_me;
  const block = enrolBlock(sp);
  useDialogKeys(dlg, onClose);
  const who = me ? "you sound" : `${person.name} sounds`;
  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={onClose} />
      <div className="li-dlg spdlg" role="dialog" aria-modal="true" aria-labelledby="sp-ct" ref={dlg}>
        <div className="lh">
          <h3 id="sp-ct">{block ? `Can't remember ${person.name}'s voice` : `Remember ${me ? "your" : `${person.name}'s`} voice?`}</h3>
          <button type="button" className="iconbtn" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
        </div>
        <div className="lb">
          {block ? (
            <p><b>{block}</b> Remember it from another recording, or record a voice sample on the People page.</p>
          ) : (
            <>
              <p>Whisper ASR keeps a <b>voiceprint</b> — numbers made from how {who}, not the recording — so it can name {me ? "you" : person.name} in new recordings.</p>
              <ul className="spticks">
                <li><Icon name="check" /><span>Stays on this computer. Never in exports, documents, the API or Home Assistant unless you turn that on.</span></li>
                <li><Icon name="check" /><span>You can see and delete it any time on the <b>People</b> page.</span></li>
                <li><Icon name="check" /><span>A guess, never a lock: a name is never used to unlock anything.</span></li>
              </ul>
              {!me && person.consent_at && <p className="spnote">{person.name} agreed on {new Date(person.consent_at).toLocaleDateString(undefined, { day: "numeric", month: "short" })}.</p>}
              {!me && !person.consent_at && (
                <label className="spck spagree">
                  <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
                  <span><b>{person.name} agreed to have their voice remembered</b></span>
                  <small>Needed once per person. Recorded with today's date.</small>
                </label>
              )}
            </>
          )}
        </div>
        <div className="lf">
          {block ? (
            <button type="button" className="btn" style={{ marginLeft: "auto" }} onClick={onClose}>OK</button>
          ) : (
            <>
              <button type="button" className="btn" onClick={onClose}>Cancel</button>
              <button type="button" className="btn primary" style={{ marginLeft: "auto" }} disabled={busy || (!me && !agreed && !person.consent_at)}
                onClick={async () => { setBusy(true); if (!(await onDone())) setBusy(false); }}>
                {me ? "Remember my voice" : "Remember voice"}
              </button>
            </>
          )}
        </div>
      </div>
    </>,
    document.body,
  );
}

/** 78-6: the quiet strip under the toolbar while speakers are found (queued / running / failed), or a result. */
export function SpeakersStrip({ job, ui }: { job: JobDetail; ui: SpeakerUi }) {
  const st = job.speakers?.status;
  const engine = useStore((s) => !!s.settings?.speakers_engine);   // installed later: the strip goes, Re-run ▾ offers Find speakers
  const [busy, setBusy] = useState(false);
  const retry = async () => {
    setBusy(true);
    await ui.act(async () => upsertJob(await api.speakers.run(job.id)));
    setBusy(false);
  };
  return (
    <>
      {st === "running" && (
        <div className="spstrip" role="status"><span className="spin" aria-hidden="true" /><span><b>Finding speakers…</b> <span className="muted">· names appear on the lines when it's done</span></span></div>
      )}
      {st === "queued" && (
        <div className="spstrip" role="status"><span className="spin" aria-hidden="true" /><span><b>Waiting to find speakers</b> <span className="muted">· the transcript is ready to use</span></span></div>
      )}
      {st === "skipped" && job.speakers?.error === "no_engine" && !engine && (
        <div className="spstrip" role="status">
          <Icon name="people" />
          <span><b>Speakers not looked for</b> <span className="muted">· the speaker engine isn't installed on this server yet. The transcript is fine.</span></span>
        </div>
      )}
      {st === "failed" && (
        <div className="spstrip bad" role="alert">
          <Icon name="alert" />
          <span><b>Couldn't find speakers</b> — {job.speakers?.error ?? "the speaker step failed"}. The transcript is fine.</span>
          <button type="button" className="btn sm" disabled={busy} onClick={() => void retry()}>Try again</button>
        </div>
      )}
      {ui.note && (
        <div className={`spstrip${ui.note.ok ? "" : " bad"}`} role={ui.note.ok ? "status" : "alert"}>
          <Icon name={ui.note.ok ? "check" : "alert"} />
          <span>{ui.note.text}</span>
          <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => ui.setNote(null)}><Icon name="x" /></button>
        </div>
      )}
    </>
  );
}

const HOW_MANY = ["Auto", "2", "3", "4", "5", "6+"] as const;

/** 78-5: the Speakers tab — who spoke, how much, recognised, remember, play, rename, merge, re-run. */
export function SpeakersPanel({ job }: { job: JobDetail }) {
  const ui = useSpeakerUi(job);
  const { list } = ui;
  const st = job.speakers?.status ?? "none";
  const total = list.reduce((a, s) => a + s.talk_sec, 0) || 1;
  const recognised = list.filter((s) => s.match === "auto").length;
  const [rerun, setRerun] = useState(false);
  const canRerun = st !== "running" && st !== "queued" && job.audio_available;
  const [howMany, setHowMany] = useState<(typeof HOW_MANY)[number]>("Auto");
  const [more, setMore] = useState<string | null>(null);
  const moreRef = useRef<HTMLElement | null>(null);
  const firstLine = (key: string) => (job.segments ?? []).find((s) => s.speaker_key === key);
  const run = async () => {
    setRerun(false);
    const hint = howMany === "Auto" ? {} : howMany === "6+" ? { min: 6 } : { num: Number(howMany) };
    await ui.act(async () => upsertJob(await api.speakers.run(job.id, hint as { num?: number })));
  };

  const header = (
    <div className="spph">
      <h3>{st === "running" || st === "queued" ? "Speakers" : plural(list.length, "speaker")}</h3>
      {st === "done" && (
        <span className="sub">found automatically · {relTime(job.speakers?.at)}{recognised ? ` · ${recognised} recognised` : ""}</span>
      )}
      {(st === "running" || st === "queued") && (
        <span className="sub"><span className="spin" aria-hidden="true" /> {st === "queued" ? "Waiting to find speakers" : "Finding speakers…"} · the transcript is ready to use</span>
      )}
      {canRerun && (
        <span className="end">
          <button type="button" className="btn sm" aria-haspopup="dialog" aria-expanded={rerun} onClick={() => setRerun((x) => !x)}>
            <Icon name="restart" />Re-run speakers<Icon name="chev" />
          </button>
        </span>
      )}
    </div>
  );

  return (
    <div className="spp">
      {header}
      {rerun && (
        <div className="spop rerun" role="dialog" aria-label="Re-run speakers">
          <div className="spb">
            <span className="splab" id="sp-hm">How many people spoke?</span>
            <div className="seg sm" role="group" aria-labelledby="sp-hm">
              {HOW_MANY.map((n) => <button key={n} type="button" aria-pressed={howMany === n} onClick={() => setHowMany(n)}>{n}</button>)}
            </div>
            <span className="spnote">Names you gave are kept. Lines you moved by hand stay where you put them.</span>
          </div>
          <div className="spf">
            <button type="button" className="btn sm push" onClick={() => setRerun(false)}>Cancel</button>
            <button type="button" className="btn sm primary" onClick={() => void run()}>Re-run</button>
          </div>
        </div>
      )}
      <SpeakersStrip job={{ ...job, speakers: st === "failed" ? job.speakers : undefined }} ui={ui} />
      {!job.audio_available && list.length > 0 && (
        <div className="spstrip"><Icon name="alert" /><span>The audio was deleted. You can still rename and merge speakers; finding them again needs the audio.</span></div>
      )}
      {(st === "running" || st === "queued") && !list.length ? (
        <table className="dt spt" aria-busy="true"><tbody>
          {[0, 1, 2].map((i) => <tr key={i}><td><span className="skeleton" style={{ width: 140, display: "block" }} /></td><td><span className="skeleton" style={{ width: 220, display: "block" }} /></td><td><span className="skeleton" style={{ width: 90, display: "block" }} /></td></tr>)}
        </tbody></table>
      ) : list.length === 1 && st === "done" ? (
        <p className="spfoot">Only one voice was found. If more people spoke, re-run with the number of people.</p>
      ) : list.length > 0 ? (
        <>
          <div className="tw">
            <table className="dt spt">
              <thead><tr><th>Speaker</th><th>Talk time</th><th className="num">Lines</th><th>Voice</th><th><span className="sr">Actions</span></th></tr></thead>
              <tbody>
                {list.map((s) => {
                  const pct = Math.round((s.talk_sec / total) * 100);
                  return (
                    <tr key={s.key} className={slotClass(s)}>
                      <td>
                        <span className="who">
                          <NameChip sp={s} name={s.name} onClick={(el) => ui.openName(s.key, el)} />
                          <small>{speakerStatus(s)}</small>
                          <SuggestionChip sp={s} onAnswer={ui.suggest} />
                        </span>
                      </td>
                      <td><span className="sptt"><span className="trk" aria-hidden="true"><i style={{ width: `${pct}%` }} /></span><span className="v">{fmtClock(s.talk_sec)} · {pct}%</span></span></td>
                      <td className="num mono">{s.segments}</td>
                      <td>
                        {s.person && (s.match === "auto" || s.remembered) ? <span className="spok">✓ Remembered</span>
                          : s.can_enrol ? <button type="button" className="btn sm" onClick={(e) => void ui.rememberFor(s, e.currentTarget)}>Remember voice</button>
                          : s.enrol_block === "no_fingerprint" && canRerun ? <button type="button" className="btn sm" aria-haspopup="dialog" aria-expanded={rerun} onClick={() => setRerun(true)}>Find speakers again to remember</button>
                          : <span className="sub">{s.enrol_block === "short" ? "too little speech" : s.enrol_block === "no_fingerprint" ? "no voice fingerprint" : "audio deleted"}</span>}
                      </td>
                      <td>
                        <span className="spacts">
                          <ClipPlay url={urls.speakerClip(job.id, s.key)} disabled={!job.audio_available} title={job.audio_available ? undefined : "The audio was deleted"} label={`Play a sample of ${s.name}`} />
                          <button type="button" className="btn sm" onClick={(e) => ui.openName(s.key, e.currentTarget)}>Rename</button>
                          <button type="button" className="iconbtn" aria-label={`More for ${s.name}`} aria-haspopup="menu" aria-expanded={more === s.key}
                            onClick={(e) => { moreRef.current = e.currentTarget; setMore((m) => (m === s.key ? null : s.key)); }}>
                            <Icon name="more" />
                          </button>
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="spfoot">Wrong split? Use <b>⋯ → Merge into…</b>, or re-run with the number of people. <HowItWorks /></div>
        </>
      ) : st !== "failed" ? (
        <div className="sempty">
          <div className="ic"><Icon name="people" /></div>
          <h3>No speakers yet</h3>
          <p>Speakers haven't been looked for in this recording.</p>
        </div>
      ) : null}
      {more && (
        <PortalMenu anchor={moreRef} onClose={() => setMore(null)} width={240}>
          <div className="menu pmenu" role="menu" aria-label="Speaker actions" onKeyDown={(e) => e.key === "Escape" && setMore(null)}>
            {more !== "you" && list.length > 1 && (
              <button type="button" role="menuitem" onClick={() => { setMore(null); ui.openName(more, moreRef.current!, true); }}>Merge into…</button>
            )}
            <button type="button" role="menuitem" onClick={() => { const s = firstLine(more); setMore(null); if (s) navigate(hrefFor.jobTab(job.id, "transcript", s.start)); }}>Show their lines</button>
            {!isMe(ui.byKey[more]) && (
              <button type="button" role="menuitem" onClick={() => { setMore(null); ui.openName(more, moreRef.current!, false, true); }}>This is me…</button>
            )}
          </div>
        </PortalMenu>
      )}
      {ui.ui}
    </div>
  );
}
