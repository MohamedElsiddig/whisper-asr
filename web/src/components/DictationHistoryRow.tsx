import { useState } from "react";
import { api } from "../api/client";
import { setSettings, useStore } from "../api/store";
import { plural } from "../lib/format";
import { hrefFor } from "../lib/router";
import { Switch } from "./Switch";

/**
 * #72-2 (owner-approved 9 Nov): the `Dictation history` row of the Dictation card, after Launch at login. The #71-7
 * Switch, on by default (`dictation_history`, PUT /api/settings). Turning it off never deletes anything — the takes
 * already kept stay until Clear dictation history removes them. Renders a `<dt>`/`<dd>` pair for the card's `.kv`.
 */
export function DictationHistoryRow({ disabled = false }: { disabled?: boolean }) {
  const settings = useStore((s) => s.settings);
  const [draft, setDraft] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const on = draft ?? settings?.dictation_history !== false;
  const days = settings?.audio_retention_days;
  const audio = days === 0 ? "audio removed after transcription" : days == null ? "audio kept" : `audio ${plural(days, "day")}`;

  async function toggle(next: boolean) {
    setDraft(next);
    setSaving(true);
    setErr(null);
    try {
      setSettings(await api.saveSettings({ dictation_history: next }));
    } catch (e) {
      setErr(`Couldn't save: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setDraft(null);
      setSaving(false);
    }
  }

  return (
    <>
      <dt id="dict-hist-l">Dictation history</dt>
      <dd className="dict-hist-row">
        <Switch
          id="dict-hist"
          checked={on}
          disabled={disabled || saving || !settings}
          labelledBy="dict-hist-l dict-hist-w"
          describedBy="dict-hist-s"
          onChange={(next) => void toggle(next)}
        >
          <span id="dict-hist-w">Keep dictation history</span>
        </Switch>
        <span className="sub" id="dict-hist-s">
          {on ? (
            <>
              every take, even when clean-up or paste fails · {audio} (<a href={hrefFor.systemSection("retention")}>Retention</a>) ·{" "}
              <a href={hrefFor.dictation}>Open history</a>
            </>
          ) : (
            "new takes aren't kept · the ones already kept stay until you clear them"
          )}
        </span>
        {err && <span className="msg bad" role="alert">{err}</span>}
      </dd>
    </>
  );
}
