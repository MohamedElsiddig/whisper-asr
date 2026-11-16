import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, urls } from "../api/client";
import { DEFER, useChange } from "../api/changes";
import { useStore } from "../api/store";
import type { Person, VoiceMatch } from "../api/types";
import { Icon } from "../components/Icons";
import { ClipPlay, HowItWorks, useDialogKeys } from "../components/Speakers";
import { Switch } from "../components/Switch";
import { fmtClock, MONTHS, plural } from "../lib/format";
import { readMicId } from "../lib/mics";
import { useRecorder } from "../lib/recorder";
import { hrefFor } from "../lib/router";
import { speakersError } from "../lib/speakers";

const day = (iso: string | null) => {
  const d = iso ? new Date(iso) : null;
  return d && !isNaN(+d) ? `${d.getDate()} ${MONTHS[d.getMonth()]}` : "—";
};

/**
 * #78-11 C + 78-12 (approved 11 Nov): People & voices on its own page — who the app can name, their remembered
 * voices, the Recordings / Home Assistant switches, and Forget all voices. A voice is remembered from a recording's
 * speaker (Speakers tab → Remember voice, with the consent tick) or from a voice sample (S4); voices stay on this computer.
 */
export function PeoplePage() {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [forget, setForget] = useState<"idle" | "confirm" | "busy">("idle");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    if (busy) return DEFER;
    try {
      setPeople(await api.people.list());
      setErr(null);
    } catch (e) {
      setErr(speakersError(e));
    }
  };
  useEffect(() => void load(), []); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("people", load);

  /** Every write: one request, then the list again (the answer of a PATCH is one person). True when it worked. */
  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true);
    setNote(null);
    let done = false;
    try {
      await fn();
      done = true;
      if (ok) setNote({ ok: true, text: ok });
    } catch (e) {
      setNote({ ok: false, text: speakersError(e) });
    }
    setBusy(false);
    setPeople(await api.people.list().catch(() => people));
    return done;
  };
  const prints = (people ?? []).reduce((a, p) => a + p.voiceprints.length, 0);

  return (
    <main className="page" id="p-people">
      <section className="card ppl" aria-labelledby="ppl-h">
        <div className="ch">
          <h2 id="ppl-h">People &amp; voices</h2>
          <span className="note left">who the app can name in recordings</span>
          <span className="end">
            <button type="button" className="btn sm primary" aria-expanded={adding} onClick={() => setAdding((x) => !x)}>Add person</button>
          </span>
        </div>
        {adding && (
          <NameForm label="New person's name" submit="Add" busy={busy} onCancel={() => setAdding(false)}
            onSave={(name) => void act(async () => { await api.people.create(name); setAdding(false); })} />
        )}
        {note && (
          <div className={`spstrip${note.ok ? "" : " bad"}`} role={note.ok ? "status" : "alert"}>
            <Icon name={note.ok ? "check" : "alert"} /><span>{note.text}</span>
            <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setNote(null)}><Icon name="x" /></button>
          </div>
        )}
        {err ? (
          <div className="sempty" role="alert">
            <div className="ic"><Icon name="alert" /></div>
            <h3>Couldn't load people</h3>
            <p>{err}</p>
            <button type="button" className="btn" onClick={() => void load()}>Try again</button>
          </div>
        ) : people == null ? (
          <div className="pplrows" aria-busy="true" aria-label="Loading people">
            {[0, 1, 2].map((i) => <div key={i} className="pplr"><span className="skeleton" style={{ width: 180, display: "block" }} /></div>)}
          </div>
        ) : people.length === 0 ? (
          <div className="sempty">
            <div className="ic"><Icon name="people" /></div>
            <h3>No people yet</h3>
            <p>Name a speaker in a transcript (Speakers tab) and tick “Remember this voice”, or add a person here.</p>
          </div>
        ) : (
          <div className="pplrows">
            {people.map((p) => (
              <PersonRow key={p.id} p={p} open={open === p.id} busy={busy} onToggle={() => setOpen((o) => (o === p.id ? null : p.id))} act={act} />
            ))}
          </div>
        )}
        <div className="sysdanger">
          <div className="hist">
            <dl className="kv">
              <dt>Forget all voices</dt>
              <dd>
                <div className="histrow">
                  <span className="sub">{prints ? `Deletes ${plural(prints, "voiceprint")} and the voice fingerprints kept for your recordings. Names on recordings stay.` : "No voices are kept."}</span>
                  <button type="button" className="btn sm ghost danger" disabled={!prints || forget !== "idle"} onClick={() => setForget("confirm")}>Forget all voices…</button>
                </div>
              </dd>
            </dl>
          </div>
        </div>
        {forget !== "idle" && (
          <div className="confirm" role="alertdialog" aria-labelledby="ppl-fg">
            <p id="ppl-fg"><b>Forget all voices?</b> This deletes {plural(prints, "voiceprint")} and the fingerprints of every recording. Nobody is recognised until you remember a voice again. Names already on recordings stay.</p>
            <div className="cbtns">
              <button type="button" className="btn sm" onClick={() => setForget("idle")}>Cancel</button>
              <button type="button" className="btn sm dangerfill" disabled={forget === "busy"} onClick={() => {
                setForget("busy");
                void act(async () => {
                  const r = await api.people.forgetAll();
                  setNote({ ok: true, text: `All voices forgotten — ${plural(r.voiceprints, "voiceprint")} and ${plural(r.centroids, "recording fingerprint")} deleted. Names on recordings are kept.` });
                }).then(() => setForget("idle"));
              }}>Forget all voices</button>
            </div>
          </div>
        )}
        <p className="pplhint">Voices stay on this computer — never exported, never sent to a text model or the API. A speaker name is a guess and never unlocks anything.</p>
        <HowItWorks />
      </section>
    </main>
  );
}

export function NameForm({ label, submit, initial = "", busy, onSave, onCancel, max = 80 }: { label: string; submit: string; initial?: string; busy: boolean; onSave: (name: string) => void; onCancel: () => void; max?: number }) {
  const [name, setName] = useState(initial);
  return (
    <form className="pplform" onSubmit={(e) => { e.preventDefault(); if (name.trim()) onSave(name.trim()); }}>
      <input className="spname" aria-label={label} placeholder={label} value={name} maxLength={max} autoFocus onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && onCancel()} />
      <button type="submit" className="btn sm primary" disabled={busy || !name.trim()}>{submit}</button>
      <button type="button" className="btn sm" onClick={onCancel}>Cancel</button>
    </form>
  );
}

function PersonRow({ p, open, busy, onToggle, act }: { p: Person; open: boolean; busy: boolean; onToggle: () => void; act: (fn: () => Promise<unknown>, ok?: string) => Promise<boolean> }) {
  const jobs = useStore((s) => s.jobs);
  const [renaming, setRenaming] = useState(false);
  const [del, setDel] = useState(false);
  const [recording, setRecording] = useState(false);
  const [found, setFound] = useState<VoiceMatch[] | null>(null);
  const [finding, setFinding] = useState(false);
  const [findErr, setFindErr] = useState<string | null>(null);
  const find = async () => {
    setFinding(true);
    setFindErr(null);
    setFound(null);
    try {
      setFound((await api.people.match(p.id)).matches);
    } catch (e) {
      setFindErr(speakersError(e));
    }
    setFinding(false);
  };
  /** Nothing is named until this click (S4: matches are suggestions only). */
  const apply = (m: VoiceMatch) =>
    void act(() => api.speakers.patch(m.job_id, m.key, { person_id: p.id }), `${m.name} in ${m.filename} is now ${p.name}.`).then(
      (ok) => ok && setFound((f) => f?.filter((x) => x !== m) ?? null),
    );
  const secs = p.voiceprints.reduce((a, v) => a + v.seconds, 0);
  const voices = p.voiceprints.length ? `${plural(p.voiceprints.length, "voice")} · ${fmtClock(secs)}` : "No voice remembered";
  const detailsId = `ppl-d-${p.id}`;
  return (
    <>
      <div className={`pplr${open ? " open" : ""}`}>
        <span className="nm">
          <span className={`spav ${p.is_me ? "sp-you" : "sp-oth"}`} aria-hidden="true">{[...p.name][0]}</span>
          <span className="t">
            <b>{p.name}{p.is_me && <span className="tagme">me</span>}</b>
            <small>{voices} · in {plural(p.recordings, "recording")}</small>
          </span>
        </span>
        <span className="rc">
          {p.voiceprints.length ? (
            <>
              <Switch checked={p.recognise} disabled={busy} stateWord={false} onChange={(v) => void act(() => api.people.patch(p.id, { recognise: v }))} label={`Recognise ${p.name} in recordings`}>Recordings</Switch>
              <Switch checked={p.recognise_ha} disabled={busy} stateWord={false} onChange={(v) => void act(() => api.people.patch(p.id, { recognise_ha: v }))} label={`Recognise ${p.name} for Home Assistant`}>Home Assistant</Switch>
            </>
          ) : (
            <span className="why">Remember a voice to recognise {p.name}</span>
          )}
        </span>
        <button type="button" className="btn sm ghost" aria-expanded={open} aria-controls={detailsId} aria-label={`Details for ${p.name}`} onClick={onToggle}>
          Details<Icon name="chev" />
        </button>
      </div>
      {open && (
        <div className="ppld" id={detailsId}>
          <div className="subh">Voices</div>
          {p.voiceprints.length === 0 && <p className="sub">No voice yet. Record a voice sample, or use Remember voice in a recording's Speakers tab.</p>}
          {p.voiceprints.map((v) => {
            const j = v.job_id ? jobs.find((x) => x.id === v.job_id) : null;
            return (
              <div key={v.id} className="pplvp">
                <span>
                  {v.job_id ? <a href={hrefFor.job(v.job_id)}>{j?.filename ?? "A recording"}</a> : "Voice sample · recorded here"}
                  <small> · {day(v.created_at)} · {fmtClock(v.seconds)}</small>
                </span>
                {v.source === "job" && <ClipPlay url={urls.voiceClip(p.id, v.id)} label={`Play this voice of ${p.name}`} />}
                <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => void act(() => api.people.removeVoice(p.id, v.id), "Voice removed.")}>Remove</button>
              </div>
            );
          })}
          {renaming ? (
            <NameForm label={`New name for ${p.name}`} submit="Rename" initial={p.name} busy={busy} onCancel={() => setRenaming(false)}
              onSave={(name) => void act(async () => { await api.people.patch(p.id, { name }); setRenaming(false); })} />
          ) : (
            <div className="row">
              <button type="button" className="btn sm" aria-haspopup="dialog" onClick={() => setRecording(true)}>Record a voice sample…</button>
              <button type="button" className="btn sm" disabled={finding} onClick={() => void find()}>{finding ? "Looking…" : "Find in past recordings"}</button>
              <button type="button" className="btn sm ghost" onClick={() => setRenaming(true)}>Rename</button>
              <button type="button" className="btn sm ghost danger push" onClick={() => setDel(true)}>Delete person…</button>
            </div>
          )}
          {findErr && (
            <div className="spstrip bad" role="alert"><Icon name="alert" /><span>{findErr}</span></div>
          )}
          {found && (
            <div className="pplfound" role="status">
              <p>
                {found.length ? <><b>{p.name} may be in {plural(found.length, "more recording")}</b> — nothing is named until you choose “This is {p.name}”.</>
                  : <>No other recordings sound like {p.name}.</>}
              </p>
              {found.map((m) => (
                <div key={`${m.job_id}/${m.key}`} className="pplvp">
                  <span>
                    <a href={hrefFor.job(m.job_id)}>{m.filename}</a>
                    <small> · {m.name} · {fmtClock(m.talk_sec)} · {Math.round(m.score * 100)}% match</small>
                  </span>
                  <span className="spacts">
                    <ClipPlay url={urls.speakerClip(m.job_id, m.key)} label={`Play ${m.name} in ${m.filename}`} />
                    <button type="button" className="btn sm" disabled={busy} onClick={() => apply(m)}>This is {p.name}</button>
                  </span>
                </div>
              ))}
            </div>
          )}
          {recording && (
            <SampleDialog person={p} onClose={() => setRecording(false)}
              onDone={(extra) => { setRecording(false); void act(async () => undefined, `${p.is_me ? "Your" : `${p.name}'s`} voice remembered.${extra}`); }} />
          )}
          {del && (
            <div className="confirm rmc" role="alertdialog" aria-labelledby={`ppl-del-${p.id}`}>
              <p id={`ppl-del-${p.id}`}><b>Delete {p.name}?</b> Their {plural(p.voiceprints.length, "voice")} {p.voiceprints.length === 1 ? "is" : "are"} deleted too. Recordings fall back to the name you gave there, or “Speaker N”.</p>
              <div className="cbtns">
                <button type="button" className="btn sm" onClick={() => setDel(false)}>Cancel</button>
                <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void act(() => api.people.remove(p.id), `${p.name} deleted.`)}>Delete</button>
              </div>
            </div>
          )}
          <div className="cons">
            {p.is_me ? "Your own voice" : p.consent_at ? `${p.name} agreed on ${day(p.consent_at)}` : "No consent recorded"} · voices stay on this computer.
          </div>
        </div>
      )}
    </>
  );
}

/** 78-12 "Record a voice sample…": about 30 s read aloud (or a file), consent first, then one upload; never a job. */
const SAMPLE_SEC = 30;
function SampleDialog({ person, onClose, onDone }: { person: Person; onClose: () => void; onDone: (extra: string) => void }) {
  const [err, setErr] = useState<string | null>(null);
  const rec = useRecorder({ onUnexpectedEnd: () => setErr("The microphone stopped; record again.") });
  const dlg = useRef<HTMLDivElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  /** The last take, kept so Try again re-sends it after too_short or a network error (no re-recording). */
  const [take, setTake] = useState<{ blob: Blob; name: string } | null>(null);
  const me = person.is_me;
  const ok = me || !!person.consent_at || agreed;
  const live = rec.st.phase === "recording";
  const close = () => {
    rec.discard();
    onClose();
  };
  // Esc doesn't throw a take away while recording (Cancel and ✕ still do).
  useDialogKeys(dlg, live ? () => undefined : close);
  // Start ↔ Save swap the focused button out: keep the focus inside the dialog so the Tab trap holds.
  useEffect(() => {
    if (!dlg.current?.contains(document.activeElement)) dlg.current?.focus();
  }, [live, busy]);
  const upload = async (blob: Blob, name: string) => {
    setTake({ blob, name });
    setBusy(true);
    setErr(null);
    try {
      if (!me && !person.consent_at) await api.people.patch(person.id, { consent: true });
      await api.people.sample(person.id, blob, name);
    } catch (e) {
      const code = e instanceof ApiError ? (e.body as { code?: string } | null)?.code : null;
      setErr(code === "no_engine" ? "Voice samples need the speaker engine, which isn't installed on this server yet." : speakersError(e));
      setBusy(false);
      return;
    }
    // The first voice switches recognition on; a switch the owner turned off stays off.
    let extra = "";
    if (!person.voiceprints.length && !person.recognise)
      await api.people.patch(person.id, { recognise: true }).catch(() => (extra = " Recognition couldn't be switched on — use the Recordings switch."));
    onDone(extra);
  };
  const save = async () => {
    const r = await rec.stop();
    if (r) await upload(r.blob, `voice-sample.${r.ext}`);
  };
  const left = Math.max(0, SAMPLE_SEC - Math.floor(rec.elapsed));
  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={live ? undefined : close} />
      <div className="li-dlg spdlg" role="dialog" aria-modal="true" aria-labelledby="ppl-rs" ref={dlg} tabIndex={-1}>
        <div className="lh">
          <h3 id="ppl-rs">Record {me ? "your" : `${person.name}'s`} voice</h3>
          <button type="button" className="iconbtn" aria-label="Close" onClick={close}><Icon name="x" /></button>
        </div>
        <div className="lb">
          <p>{me ? "Read this aloud" : `Ask ${person.name} to read this aloud`} in a normal voice — about {SAMPLE_SEC} seconds.</p>
          <p className="spread">“The garden opens at nine on Saturdays. Bring gloves, water and a hat. We plant tomatoes first, then beans, and the herbs go along the fence by the gate.”</p>
          <div className="sprec" role="status" aria-live="off">
            {live && <span className="recdot" aria-hidden="true" />}
            <b className="mono">{fmtClock(rec.elapsed)}</b>
            <span className="meter" aria-hidden="true"><i style={{ width: `${Math.round(rec.level * 100)}%` }} /></span>
            <span className="sub">{live ? (left ? `${left} s to go` : "Enough — save when ready") : busy ? "Saving…" : ""}</span>
          </div>
          {!me && !person.consent_at && (
            <label className="spck spagree">
              <input type="checkbox" checked={agreed} disabled={busy} onChange={(e) => setAgreed(e.target.checked)} />
              <span><b>{person.name} agreed to have their voice remembered</b></span>
              <small>Needed before recording. Recorded with today's date.</small>
            </label>
          )}
          {(err ?? rec.error) && (
            <p className="spnote bad" role="alert">
              {err ?? rec.error}
              {err && take && !busy && <> <button type="button" className="lnk" onClick={() => void upload(take.blob, take.name)}>Try again</button></>}
            </p>
          )}
          <p className="spnote">The sample is used to make {me ? "your" : `${person.name}'s`} voiceprint, then deleted. It never becomes a recording.</p>
        </div>
        <div className="lf">
          <button type="button" className="btn" onClick={close}>Cancel</button>
          <button type="button" className="btn" disabled={!ok || live || busy} onClick={() => file.current?.click()}>Upload a file…</button>
          <input ref={file} type="file" accept="audio/*,video/*" hidden onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void upload(f, f.name);
          }} />
          {live ? (
            <button type="button" className="btn primary" style={{ marginLeft: "auto" }} disabled={left > 0 || busy} onClick={() => void save()}>Save voice</button>
          ) : (
            <button type="button" className="btn primary" style={{ marginLeft: "auto" }} disabled={!ok || busy || rec.st.phase === "mic"}
              onClick={() => { setErr(null); setTake(null); void rec.start("mic", readMicId()); }}>
              <Icon name="mic" />Start recording
            </button>
          )}
        </div>
      </div>
    </>,
    document.body,
  );
}
