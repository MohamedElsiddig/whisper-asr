import { useCallback, useEffect, useId, useState } from "react";
import { api, ApiError } from "../api/client";
import { useChange } from "../api/changes";
import type { CalendarAccount } from "../api/types";
import { relTime } from "../lib/format";
import { calendarError, codeOf } from "../lib/meetings";
import { useNow } from "../lib/useNow";
import { Icon } from "./Icons";
import { StatusChip } from "./StatusChip";
import { SkeletonRows, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";

/**
 * P5 #80-8 (approved 11 Nov), ICS links only: System → Connections → Calendars. The tile says how many are connected;
 * the card lists each link (label, Internet / Home network, masked address, last sync, Sync now, Disconnect) and adds
 * one. A private address on an internet link turns the form into a home-network link (`network: "home"`), allowed
 * for that link only.
 * Data: `GET/POST /api/calendars`, `POST /api/calendars/{id}/sync`, `DELETE /api/calendars/{id}`; topic `calendars`.
 */

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function CalendarsCard() {
  const uid = useId();
  const now = useNow(30_000);
  const [accs, setAccs] = useState<CalendarAccount[] | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [rowErr, setRowErr] = useState<{ id: string; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      setAccs((await api.calendars.list()).accounts);
      setLoadErr(null);
    } catch (e) {
      // An older app has no calendars: no tile, no card.
      if (e instanceof ApiError && e.status === 404) setMissing(true);
      else setLoadErr(msg(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  useChange("calendars", load);

  useTileReport(
    "calendars",
    missing ? "hidden"
    : !accs ? (loadErr ? { tone: "bad", word: "Couldn't load" } : { loading: true })
    : accs.length ? { tone: "ok", word: `${accs.length} connected`, value: accs.map((a) => a.label).join(" · ") }
    : { tone: "off", word: "None", value: "for meeting titles and attendees" },
  );

  async function rowAct(id: string, fn: () => Promise<unknown>, then: () => void) {
    setRowErr(null);
    try {
      await fn();
      then();
    } catch (e) {
      setRowErr({ id, text: msg(e) });
    }
  }
  const sync = (a: CalendarAccount) => rowAct(a.id, () => api.calendars.sync(a.id), () => setAccs((xs) => xs?.map((x) => (x.id === a.id ? { ...x, status: "syncing" } : x)) ?? xs));
  const disconnect = (id: string) => rowAct(id, () => api.calendars.remove(id), () => { setConfirm(null); setAccs((xs) => xs?.filter((x) => x.id !== id) ?? xs); });

  if (missing) return null;
  return (
    <section className="card p80-cal" aria-labelledby={`${uid}-h`}>
      <div className="ch">
        <h2 id={`${uid}-h`}>Calendars</h2>
        <span className="note left">titles and attendees for your meeting recordings · read-only</span>
        <span className="end">
          <button type="button" className="btn sm primary" aria-expanded={adding} disabled={!accs} onClick={() => setAdding(true)}>Add calendar link</button>
        </span>
      </div>
      {!accs && !loadErr && <SkeletonRows rows={2} label="Loading calendars…" />}
      {loadErr && <SysError onRetry={() => void load()}>{accs ? `Couldn't refresh the calendars: ${loadErr}` : `Couldn't load the calendars. ${loadErr}`}</SysError>}
      {adding && <AddLink onCancel={() => setAdding(false)} onAdded={(a) => { setAccs((xs) => [...(xs ?? []), a]); setAdding(false); }} />}
      {accs && !accs.length && !adding && (
        <div className="p80-empty">
          <h3>No calendars yet</h3>
          <p>Add one so a recording gets its meeting's title and attendees. Nothing is written to your calendars.</p>
        </div>
      )}
      {accs && accs.length > 0 && (
        <>
          <div className="p80-grp" id={`${uid}-g`}>Connected</div>
          <ul className="p80-accs" aria-labelledby={`${uid}-g`}>
            {accs.map((a) => (
              <li className="p80-acc" key={a.id} aria-label={a.label}>
                <span className={`p80-logo${a.network === "home" ? " home" : ""}`} aria-hidden="true"><Icon name={a.network === "home" ? "home" : "globe"} /></span>
                <span className="nm">
                  {a.label}
                  {a.status === "syncing" ? <StatusChip tone="busy" word="Syncing" /> : a.status === "ok" ? <StatusChip tone="ok" word="Synced" /> : <StatusChip tone="bad" word="Sync failed" />}
                </span>
                <span className="ds">
                  Calendar link · <code>{a.account_hint}</code> ·{" "}
                  <span className="p80-net"><Icon name={a.network === "home" ? "home" : "globe"} />{a.network === "home" ? "Home network" : "Internet"}</span>
                  {a.last_sync && <> · {relTime(a.last_sync, now)}</>}
                </span>
                <span className="ac">
                  <button type="button" className="btn sm ghost" disabled={a.status === "syncing"} onClick={() => void sync(a)}>Sync now</button>
                  <button type="button" className="btn sm ghost danger" aria-expanded={confirm === a.id} onClick={() => setConfirm(a.id)}>Disconnect</button>
                </span>
                {(a.status === "error" && a.last_error) || confirm === a.id || rowErr?.id === a.id ? (
                  <div className="xtra">
                    {a.status === "error" && a.last_error && <p className="p80-err">{a.last_error}</p>}
                    {confirm === a.id && (
                      <div className="p80-row p80-confirm" role="group" aria-label={`Disconnect ${a.label}`}>
                        <span>Disconnect “{a.label}”? Its link and cached events are removed; linked recordings keep their meeting.</span>
                        <button type="button" className="btn sm danger" autoFocus onClick={() => void disconnect(a.id)}>Disconnect</button>
                        <button type="button" className="btn sm ghost" onClick={() => setConfirm(null)}>Cancel</button>
                      </div>
                    )}
                    {rowErr?.id === a.id && <p className="p80-err" role="alert">{rowErr.text}</p>}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="hint p80-foot">Polled every 15 minutes, now − 1 day to now + 2 days. Tokens and attendee emails stay on this machine.</div>
    </section>
  );
}

/** Add a calendar link (ICS). `private_address` on an internet link → the home-network line + Add home-network link. */
function AddLink({ onAdded, onCancel }: { onAdded: (a: CalendarAccount) => void; onCancel: () => void }) {
  const uid = useId();
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const [home, setHome] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      onAdded(await api.calendars.add({ url: url.trim(), ...(label.trim() ? { label: label.trim() } : {}), network: home ? "home" : "internet" }));
    } catch (x) {
      const code = codeOf(x);
      if (code === "private_address" && !home) setHome(true);
      else setErr(calendarError(code, msg(x)));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="p80-box soft p80-addcal" aria-labelledby={`${uid}-h`} onSubmit={(e) => void add(e)} onKeyDown={(e) => e.key === "Escape" && onCancel()}>
      <h3 id={`${uid}-h`}>Add a calendar link</h3>
      <p>The secret address (ICS) from Google, Outlook, iCloud or your own server. It is kept like a key: only its end is shown.</p>
      <div className="p80-row p80-form">
        <input className="p80-in p80-url" type="url" aria-label="Calendar link" placeholder="https://calendar.example.com/…/basic.ics" value={url} autoFocus aria-invalid={!!err} aria-describedby={`${uid}-m`} onChange={(e) => { setUrl(e.target.value); setHome(false); setErr(null); }} />
        <input className="p80-in p80-lbl" aria-label="Name" placeholder="Name" value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)} />
        <button type="submit" className="btn sm primary" disabled={busy || !url.trim()}>{home ? "Add home-network link" : "Add"}</button>
        <button type="button" className="btn sm ghost" onClick={onCancel}>Cancel</button>
      </div>
      <div id={`${uid}-m`}>
        {err ? (
          <p className="p80-err" role="alert">{err}</p>
        ) : home ? (
          <p className="p80-row p80-homel" role="status"><Icon name="home" /><span><b>Home-network address.</b> This machine will fetch it on your network — only this link, because you added it. Other private addresses stay blocked.</span></p>
        ) : (
          <p className="sub">Checked once when you add it, then every 15 minutes.</p>
        )}
      </div>
    </form>
  );
}
