/**
 * #80-16 A (owner, 16 Nov): "Link to the calendar event happening now" — a strip in the recorder, in the "Goes into note"
 * (.ntgt) style. Nothing shows when no event is on (or calendars aren't set up, or the request fails). Never links on
 * its own: the linked event lives in the recorder context and goes with this take's upload (source=meeting).
 */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CalendarEvent } from "../api/types";
import { plural } from "../lib/format";
import { hmRange, platformLabel } from "../lib/meetings";
import { useRecorderCtx } from "../lib/RecorderContext";
import { useProviderMenu } from "./ExportBar";
import { Icon } from "./Icons";

const key = (e: CalendarEvent) => `${e.account_id}/${e.uid}/${e.starts_at}`;

export function EventLink() {
  const { event, setEvent: set } = useRecorderCtx();
  const [evs, setEvs] = useState<CalendarEvent[]>([]);
  const [cals, setCals] = useState<Record<string, string>>({});
  const mn = useProviderMenu();
  // Link / Unlink swap the button that was clicked: focus moves to the new one instead of falling to the page.
  const box = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  const setEvent = (e: CalendarEvent | null) => {
    moved.current = true;
    set(e);
  };
  useEffect(() => {
    if (moved.current) box.current?.querySelector<HTMLElement>("button")?.focus();
    moved.current = false;
  }, [event]);

  const linked = useRef(event);
  linked.current = event;

  // shortcut: polls every 60 s and on tab return while the page is visible (no SSE topic for the event cache); upgrade
  // if one is added. The read on mount (page load, Record start) always runs; the poll skips while a link is set.
  useEffect(() => {
    let live = true;
    const load = (always = false) => {
      if (document.visibilityState === "hidden" || (!always && linked.current)) return;
      api.calendars.now().then((r) => {
        if (!live) return;
        const items = r?.items ?? [];
        setEvs(items);
        // A linked event /now no longer returns is dropped unless it is still running (cancelled, or ended).
        const l = linked.current, now = Date.now();
        if (l && !items.some((e) => key(e) === key(l)) && !(Date.parse(l.starts_at) <= now && now < Date.parse(l.ends_at))) set(null);
        if (items.length) api.calendars.list().then((c) => live && setCals(Object.fromEntries((c?.accounts ?? []).map((a) => [a.id, a.label]))), () => {});
      }, () => live && setEvs([]));
    };
    load(true);
    const t = setInterval(load, 60_000);
    const vis = () => load();
    document.addEventListener("visibilitychange", vis);
    return () => {
      live = false;
      clearInterval(t);
      document.removeEventListener("visibilitychange", vis);
    };
  }, [set]);

  const meta = (e: CalendarEvent, withTime: boolean) =>
    [withTime && hmRange(e.starts_at, e.ends_at), platformLabel(e.platform), cals[e.account_id] && `${cals[e.account_id]} calendar`].filter(Boolean).join(" · ");

  if (event) {
    const n = event.attendees.length;
    return (
      <div className="ntgt evl on" ref={box}>
        <Icon name="cal" />
        <span className="tx" role="status">
          Linked to <b>{event.title}</b>
          <span className="nt-sub">{[hmRange(event.starts_at, event.ends_at), platformLabel(event.platform)].filter(Boolean).join(" · ")} · its title{n ? ` and ${plural(n, "invitee")}` : ""} go with this recording</span>
        </span>
        <button type="button" className="btn sm ghost" aria-label={`Unlink ${event.title}`} onClick={() => setEvent(null)}><Icon name="x" />Unlink</button>
      </div>
    );
  }
  if (!evs.length) return null;
  if (evs.length > 1)
    return (
      <div className="ntgt evl" ref={box}>
        <Icon name="cal" />
        <span className="tx" role="status">
          <b>{evs.length} events now</b>
          <span className="nt-sub">{evs.map((e) => e.title).join(" · ")}</span>
        </span>
        <span ref={mn.wrap}>
          <button ref={mn.toggle} type="button" className="btn sm" aria-haspopup="menu" aria-expanded={mn.open} onClick={() => mn.setOpen((o) => !o)}>
            Link <Icon name="chev" />
          </button>
          {mn.open && (
            <div className="menu" role="menu" aria-label="Link to" ref={mn.menu} onKeyDown={mn.onMenuKey}>
              {evs.map((e) => (
                <button key={key(e)} type="button" role="menuitem" onClick={() => { mn.setOpen(false); setEvent(e); }}>
                  <b>{e.title}</b>
                  <span className="sub">{meta(e, true)}</span>
                </button>
              ))}
            </div>
          )}
        </span>
      </div>
    );
  const e = evs[0];
  const mins = Math.ceil((Date.parse(e.starts_at) - Date.now()) / 60_000);
  return (
    <div className="ntgt evl" ref={box}>
      <Icon name="cal" />
      <span className="tx" role="status">
        <b>{e.title}</b> · {mins > 0 ? `starts in ${mins} min` : `now, ${hmRange(e.starts_at, e.ends_at)}`}
        <span className="nt-sub">{[meta(e, false), e.attendees.length && `${e.attendees.length} invited`].filter(Boolean).join(" · ")}</span>
      </span>
      <button type="button" className="btn sm" aria-label={`Link to ${e.title}`} onClick={() => setEvent(e)}>Link</button>
    </div>
  );
}
