/**
 * P3.8 · S2 (change 34, approved): the quiet-speech chip, the recorder hint and the Live chip.
 * Copy and number formatting live in lib/quiet.ts; these are the three places it is shown.
 */
import type { QuietMode } from "../api/types";
import { useLiveState } from "../lib/liveSession";
import { liveQuietChip, type QuietChipView } from "../lib/quiet";
import { useRecorderCtx } from "../lib/RecorderContext";
import { Icon } from "./Icons";

/** One chip: label on the card, detail as its tooltip (the mockup's `title`). */
export function QuietChip({ chip }: { chip: QuietChipView }) {
  return (
    <span className={`qchip${chip.tone ? ` ${chip.tone}` : ""}`} title={chip.detail}>
      {chip.label}
    </span>
  );
}

/** One line under the recorder after a quiet take; dismissible, never a banner (change 34f). */
export function QuietHint({ mode, onTurnOn, onDismiss }: { mode: QuietMode; onTurnOn: () => void; onDismiss: () => void }) {
  const off = mode === "off";
  return (
    <div className="qhint" role="status">
      <Icon name="alert" />
      <span className="sp">
        That recording was quiet — {off ? "quiet speech boost is off, so it is transcribed as recorded." : "it will be boosted before transcription."}
      </span>
      {off && (
        <button type="button" className="btn sm" onClick={onTurnOn}>
          Turn it on
        </button>
      )}
      <button type="button" className="iconbtn" aria-label="Dismiss" onClick={onDismiss}>
        <Icon name="x" />
      </button>
    </div>
  );
}

/** The recorder bar's chip while recording with Live on; nothing until the backend reports a gain. */
export function LiveQuietChip() {
  const { live } = useRecorderCtx();
  const ls = useLiveState(live);
  const chip = liveQuietChip(ls.gainDb, ls.quietReason, ls.quietLimited ?? false);
  if (!chip) return null;
  return (
    <span className="recq">
      <QuietChip chip={chip} />
    </span>
  );
}
