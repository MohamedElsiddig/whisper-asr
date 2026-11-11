import { useEffect, useState } from "react";
import { api } from "../api/client";
import { loadWorkers, setSettings, useStore } from "../api/store";
import type { DictateInfo } from "../api/types";
import { Switch } from "./Switch";

/** #76-3 (approved 10 Nov): the How this works text (tooltip, label and the opened line). */
export const PREVIEW_HOW =
  "The words in the pill are a preview. When you stop, the whole take is transcribed again, cleaned up and pasted exactly as before. The preview gives way to Home Assistant, Live and jobs, and is never stored.";

const InfoGlyph = () => (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="2" />
    <path d="M12 11v5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    <circle cx="12" cy="7.8" r="1.2" fill="currentColor" />
  </svg>
);

/**
 * The sub line for each state of the 3S sheet (mockups/p76-streaming.md §5). `app` is `enabled` from `dictate.json`
 * (null = an app version without the key).
 */
export function previewSub(on: boolean, cloud: boolean, app: boolean | null, mac: boolean): string {
  if (!on) return "no device shows words while speaking · takes are unchanged";
  if (cloud) return "the default worker is a cloud service — audio is only sent once, at release";
  const who = mac ? "Mac" : "Linux";
  const tail =
    app === null
      ? "this app version has no preview — update Whisper Dictate"
      : app
        ? "on"
        : mac
          ? "off in Whisper Dictate → Settings → Recording"
          : "off in Whisper Dictate's settings (PREVIEW=off)";
  return `words appear in the pill while you speak · ${who}: ${tail}`;
}

/**
 * P8.1 item 5 (#76-3, owner-approved 10 Nov): the Dictation card's master `Live preview` row, after Clean up. The
 * #71-7 Switch, on by default (`dictation_live_preview`, PUT /api/settings), saved on toggle like Dictation history.
 * Renders a `<dt>`/`<dd>` pair for the card's `.kv`.
 */
export function LivePreviewRow({ preview, mac, disabled = false }: { preview: NonNullable<DictateInfo["preview"]>; mac: boolean; disabled?: boolean }) {
  const settings = useStore((s) => s.settings);
  const workers = useStore((s) => s.workers);
  const [draft, setDraft] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [how, setHow] = useState(false);

  // The cloud state needs the default worker; read the list once if no page has yet (throttled in the store).
  useEffect(() => {
    if (workers === null) void loadWorkers();
  }, [workers]);

  const on = draft ?? settings?.dictation_live_preview ?? preview.master ?? true;
  const cloud = !!workers?.some((w) => w.is_default && w.kind === "cloud");

  async function toggle(next: boolean) {
    setDraft(next);
    setSaving(true);
    setErr(null);
    try {
      setSettings(await api.saveSettings({ dictation_live_preview: next }));
    } catch (e) {
      setErr(`Couldn't save: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setDraft(null);
      setSaving(false);
    }
  }

  return (
    <>
      <dt id="dict-pv-l">Live preview</dt>
      <dd className="dict-pv-row">
        <Switch
          id="dict-pv"
          checked={on}
          disabled={disabled || saving || !settings}
          labelledBy="dict-pv-l"
          describedBy="dict-pv-s"
          onChange={(next) => void toggle(next)}
        />
        {on && cloud && <span className="pill warn">Not available</span>}
        <span className="sub" id="dict-pv-s">{previewSub(on, cloud, preview.enabled ?? null, mac)}</span>
        <button
          type="button"
          className="dict-pv-how"
          title={PREVIEW_HOW}
          aria-label={`How this works: ${PREVIEW_HOW}`}
          aria-expanded={how}
          aria-controls={how ? "dict-pv-how" : undefined}
          onClick={() => setHow((o) => !o)}
        >
          <InfoGlyph />
          How this works
        </button>
        {how && <span className="sub dict-pv-text" id="dict-pv-how">{PREVIEW_HOW}</span>}
        {err && <span className="msg bad" role="alert">{err}</span>}
      </dd>
    </>
  );
}
