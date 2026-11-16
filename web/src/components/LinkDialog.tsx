import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, LinkError } from "../api/client";
import { loadDetail, upsertJob, useStore } from "../api/store";
import type { Lang, LinkErrorCode, LinkJobInput, LinkPreview } from "../api/types";
import { errorCopy, isRetryable, looksLikeUrl, measuredFromMessage, previewMeta, siteLabel } from "../lib/link";
import { turboArErrorText } from "../lib/turboAr";
import { noteGone, setNoteGoneJob } from "../lib/upload";
import { dropNoteTarget, hrefFor, navigate } from "../lib/router";
import { Icon } from "./Icons";

interface Err {
  code: LinkErrorCode;
  message: string;
  retryable: boolean;
  /** Which action failed: "Try again" repeats that one, not the other. */
  origin: "resolve" | "submit";
}

type Phase = "idle" | "resolving" | "ready" | "error";

export interface LinkDialogProps {
  /** The card's Language switch, as a dropped file would use it (approved answer 8). */
  language: Lang;
  prompt: string;
  workerId: string | null;
  model: string | null;
  /** #82-2: the note the job goes into (its next part); null = none. */
  noteId?: string | null;
  onClose: () => void;
}

/**
 * Change 36 (approved): "Transcribe from a link".
 *
 * A centred modal on desktop, the app's bottom sheet on a phone. The field resolves as the owner types
 * (250 ms debounce) and on Enter; every failure is inline copy from `lib/link.errorCopy`, with the URL
 * kept in the field so a typo can be fixed instead of re-pasted.
 */
export function LinkDialog({ language, prompt, workerId, model, noteId = null, onClose }: LinkDialogProps) {
  const [url, setUrl] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [preview, setPreview] = useState<LinkPreview | null>(null);
  const [err, setErr] = useState<Err | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const version = useStore((s) => s.health?.ytdlp_version ?? null);
  const maxMinutes = useStore((s) => s.settings?.import_max_minutes ?? 180);
  const maxMb = useStore((s) => s.settings?.import_max_mb ?? 1024);

  const dlg = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  /** Only the latest lookup may write state: typing while a request is in flight is normal. */
  const seq = useRef(0);

  useEffect(() => {
    field.current?.focus();
    return () => clearTimeout(timer.current);
  }, []);

  const fail = (e: unknown, at: string, origin: Err["origin"]) => {
    const code = e instanceof LinkError ? e.code : "unknown";
    const measured = e instanceof LinkError ? e.measured : {};
    const said = e instanceof LinkError ? measuredFromMessage(code, e.message) : {};
    setErr({
      code,
      message:
        code === "unknown"
          ? turboArErrorText(e, model)
          : errorCopy(code, {
              durationSec: measured.durationSec,
              durationText: said.durationText,
              bytes: measured.bytes,
              sizeText: said.sizeText,
              site: siteLabel(at),
              maxMinutes,
              maxMb,
            }),
      retryable: (e instanceof LinkError && e.retryable) || isRetryable(code),
      origin,
    });
    setPhase("error");
  };

  const resolve = useCallback(
    async (raw: string) => {
      const s = raw.trim();
      if (!s) return;
      const id = ++seq.current;
      if (!looksLikeUrl(s)) {
        setPreview(null);
        setErr({ code: "invalid_url", message: errorCopy("invalid_url"), retryable: false, origin: "resolve" });
        setPhase("error");
        return;
      }
      setPreview(null);
      setErr(null);
      setPhase("resolving");
      try {
        const p = await api.resolveLink(s);
        if (seq.current !== id) return;
        setPreview(p);
        setPhase("ready");
      } catch (e) {
        if (seq.current !== id) return;
        fail(e, s, "resolve");
      }
    },
    // fail() only reads these two settings; keeping them in deps keeps the copy in step with the caps.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [maxMinutes, maxMb],
  );

  // Debounced lookup while the field holds a link; anything else clears the area (no nagging mid-typing).
  useEffect(() => {
    const s = url.trim();
    if (!s || !looksLikeUrl(s)) {
      seq.current++;
      setPhase("idle");
      setPreview(null);
      setErr(null);
      return;
    }
    setPreview(null);
    setErr(null);
    setPhase("resolving");
    timer.current = setTimeout(() => void resolve(s), 250);
    return () => clearTimeout(timer.current);
  }, [url, resolve]);

  const again = (s: string) => {
    clearTimeout(timer.current);
    void resolve(s);
  };

  // Esc closes; Tab stays inside the dialog (the modal is the only thing on screen).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== "Tab") return;
      const items = [...(dlg.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input, a[href]') ?? [])];
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function paste() {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) return;
      // Paste only fills the field: the 250 ms debounce does the lookup (approved 36b), so a paste and a
      // keystroke take exactly the same path.
      setUrl(text);
    } catch {
      field.current?.focus(); // no clipboard permission: the owner can still paste with the keyboard
    }
  }

  function clear() {
    seq.current++;
    clearTimeout(timer.current);
    setUrl("");
    setPhase("idle");
    setPreview(null);
    setErr(null);
    field.current?.focus();
  }

  async function transcribe() {
    if (submitting) return;
    const s = url.trim();
    // "Try again" repeats the action that failed: a lookup for a resolve error, the same POST for a submit
    // error (a busy queue or a dropped connection does not need the link looked up again).
    if (phase === "error" && err?.retryable && err.origin === "resolve") return again(s);
    if (!preview || !looksLikeUrl(s)) return;
    setSubmitting(true);
    const body: LinkJobInput = { url: s, language };
    if (prompt) body.prompt = prompt;
    if (workerId) body.worker_id = workerId;
    if (model) body.model = model;
    if (noteId) body.note_id = noteId;
    try {
      // #82-2: the note went away meanwhile (404 / 409, no job made): the link gets its own note, and its page says so.
      const job = await api.fromUrl(body).catch((e) => {
        if (!body.note_id || !noteGone(e)) throw e;
        delete body.note_id;
        return api.fromUrl(body).then((j) => (setNoteGoneJob(j.id), j));
      });
      if (noteId) dropNoteTarget(); // the target is used: Back doesn't bring it back
      upsertJob(job);
      loadDetail(job.id);
      navigate(hrefFor.job(job.id));
      onClose();
    } catch (e) {
      fail(e, s, "submit");
    } finally {
      setSubmitting(false);
    }
  }

  const retrying = phase === "error" && !!err?.retryable;
  const canGo = phase === "ready" || retrying;
  /** A URL the app could not use turns the field red; every other refusal leaves it alone. */
  const invalid = err?.code === "invalid_url" || err?.code === "url_too_long";

  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={onClose} />
      <div className="li-dlg" role="dialog" aria-modal="true" aria-labelledby="li-h" aria-describedby="li-legal" ref={dlg}>
        <div className="lh">
          <h3 id="li-h">Transcribe from a link</h3>
          <button type="button" className="iconbtn" aria-label="Close" onClick={onClose}>
            <Icon name="x" />
          </button>
        </div>
        <div className="lb" aria-busy={phase === "resolving"}>
          <div className="li-fld" data-bad={invalid ? "1" : undefined}>
            <Icon name="link" />
            <input
              ref={field}
              type="url"
              inputMode="url"
              spellCheck={false}
              placeholder="Paste a link"
              aria-label="Link to the audio"
              aria-invalid={invalid || undefined}
              aria-describedby={invalid ? "li-err" : undefined}
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return;
                e.preventDefault();
                again(url);
              }}
            />
            <button type="button" className="li-paste" onClick={() => void (url ? clear() : paste())}>
              {url ? "Clear" : "Paste"}
            </button>
          </div>
          <p className="li-help">YouTube, Vimeo, SoundCloud, or a direct audio file.</p>
          {phase === "resolving" && (
            <>
              <div className="li-sk" aria-hidden="true">
                <span className="li-thumb"><Icon name="link" /></span>
                <div className="li-pv">
                  <i style={{ width: "34%" }} />
                  <i style={{ width: "88%", height: 11 }} />
                  <i style={{ width: "52%" }} />
                </div>
              </div>
              <p className="li-sk-line"><span className="spin" />Looking up the link…</p>
            </>
          )}
          {/* A submit failure keeps the preview: the owner should still see which link failed. */}
          {(phase === "ready" || phase === "error") && preview && (
            <div className="li-prev">
              <span className="li-thumb"><Icon name="note" size={16} /></span>
              <div className="li-pv">
                <div className="li-site">{preview.site}</div>
                <div className="li-title" title={preview.title}>{preview.title}</div>
                <div className="li-meta">{previewMeta(preview, url)}</div>
              </div>
            </div>
          )}
          {phase === "error" && err && (
            <div className="li-err" id="li-err" role="alert">
              <Icon name="alert" />
              <div>{err.message}</div>
            </div>
          )}
          <p className="li-legal" id="li-legal">Only download content you have the right to use. The audio is fetched on this machine and never uploaded.</p>
        </div>
        <div className="lf">
          <span className="li-ver" title="Link downloads use yt-dlp. A newer version fixes sites that stopped working.">
            {version ? `yt-dlp ${version}` : ""}
          </span>
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button type="button" className="btn primary" disabled={!canGo || submitting} onClick={() => void transcribe()}>
            {submitting ? "Starting…" : retrying ? "Try again" : "Transcribe"}
          </button>
        </div>
      </div>
    </>,
    document.body,
  );
}
