/**
 * Change 27b: "Microphone ▾" button-select (recorder options) and "Change microphone" (quiet-mic warning).
 * Both open the same listbox: each input with ✓ and a small live level; the choice is remembered.
 * While recording, the choice applies to the next recording (switching mid-recording isn't supported).
 */
import { useEffect, useId, useRef, useState } from "react";
import { useRecorderCtx } from "../lib/RecorderContext";
import { micDisplayName, resolveMic, useMicDevices } from "../lib/mics";
import { Icon } from "./Icons";

const lvPct = (l: number | undefined) => Math.round(Math.min(1, (l ?? 0) * 1.6) * 100);

export function MicPicker({ variant, align = "start", listenWanted = false, labelledBy }: { variant: "select" | "button"; align?: "start" | "end"; listenWanted?: boolean; labelledBy?: string }) {
  const ctx = useRecorderCtx();
  const [open, setOpen] = useState(false);
  const { opts, perm, levels } = useMicDevices(open);
  const sel = resolveMic(ctx.micId, opts);
  const missing = !!ctx.micId && opts.length > 0 && perm === "granted" && !opts.some((o) => o.id === ctx.micId);
  const wrap = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const uid = useId();

  // "Mic very quiet · Change" in the global bar → open here once the recorder is on screen.
  const { micPickerWanted, setMicPickerWanted } = ctx;
  useEffect(() => {
    if (listenWanted && micPickerWanted) {
      setOpen(true);
      setMicPickerWanted(false);
      wrap.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [listenWanted, micPickerWanted, setMicPickerWanted]);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  // Focus the selected option when the list opens (or when the names arrive).
  const ready = opts.length > 0 && perm !== "asking";
  useEffect(() => {
    if (!open || !ready) return;
    const el = list.current?.querySelector<HTMLElement>("[aria-selected=true]") ?? list.current?.querySelector<HTMLElement>("[role=option]");
    el?.focus();
  }, [open, ready]);

  const close = (refocus = true) => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };
  const pick = (i: number) => {
    const o = opts[i];
    if (!o) return;
    ctx.setMic(o.id, o.id ? o.label : null);
    close();
  };
  const onKey = (e: React.KeyboardEvent) => {
    const items = [...(list.current?.querySelectorAll<HTMLElement>("[role=option]") ?? [])];
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") close();
    else if (e.key === "ArrowDown") items[(i + 1) % items.length]?.focus();
    else if (e.key === "ArrowUp") items[(i - 1 + items.length) % items.length]?.focus();
    else if (e.key === "Home") items[0]?.focus();
    else if (e.key === "End") items[items.length - 1]?.focus();
    else if ((e.key === "Enter" || e.key === " ") && i >= 0) pick(i);
    else if (e.key === "Tab") return close(false);
    else return;
    e.preventDefault();
  };

  const name = sel ? micDisplayName(sel) : ctx.micLabel ?? "Default microphone";
  const listId = `${uid}-mics`;
  return (
    <span className="mwrap" ref={wrap}>
      {variant === "select" ? (
        <button ref={trigger} type="button" className="micb" aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? listId : undefined} aria-labelledby={labelledBy ? `${labelledBy} ${uid}-nm` : undefined} onClick={() => setOpen((o) => !o)}>
          <Icon name="mic" />
          <span className="nm" id={`${uid}-nm`}>{name}</span>
          <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
        </button>
      ) : (
        <button ref={trigger} type="button" className="btn sm" aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? listId : undefined} onClick={() => setOpen((o) => !o)}>
          Change microphone
        </button>
      )}
      {open && (
        <div className={`micmenu${align === "end" ? " end" : ""}`} id={listId} role="listbox" aria-label="Microphone" ref={list} tabIndex={-1} onKeyDown={onKey}>
          <div className="mmh micro" aria-hidden="true">Microphone</div>
          {perm === "denied" ? (
            <div className="mmm err" role="alert">Microphone access is blocked. Allow it in the browser's site settings to see your microphones.</div>
          ) : perm === "unsupported" ? (
            <div className="mmm">This browser can't list microphones.</div>
          ) : !ready ? (
            <div className="mmm" aria-busy="true">{perm === "asking" ? "Allow microphone access to see your microphones…" : "Looking for microphones…"}</div>
          ) : (
            opts.map((o, i) => {
              const on = sel?.id === o.id;
              return (
                <div key={o.id ?? "default"} role="option" tabIndex={-1} aria-selected={on} onClick={() => pick(i)}>
                  <span className="ck" aria-hidden="true">{on ? "✓" : ""}</span>
                  <span className="n" title={micDisplayName(o)}>{micDisplayName(o)}</span>
                  <span className="lv" aria-hidden="true"><i style={{ width: `${lvPct(levels[o.deviceId])}%` }} /></span>
                </div>
              );
            })
          )}
          {missing && ctx.micLabel && <div className="mmm">{ctx.micLabel} isn't connected · using the default</div>}
          <div className="mmf">{ctx.active ? "Applies to your next recording · remembered" : "Matches your system input by default · remembered"}</div>
        </div>
      )}
    </span>
  );
}
